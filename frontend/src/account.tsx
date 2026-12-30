import { useCallback, useEffect, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { loadUser, logIn, logOut, PlannerError, signUp, whenLoginRefused, type User } from './api'
import { Brand, Icon, photo } from './design'

export type AccountRoute = 'login' | 'signup'

const messageOf = (failure: unknown) => failure instanceof Error ? failure.message : 'Something went wrong. Please try again.'

/**
 * Who is logged in. Only the backend decides that: this asks it when the page loads, when it
 * refuses a request, and when the traveler comes back to this tab. `undefined` means not known yet.
 */
export function useAccount(onLeave: () => void) {
  const [user, setUser] = useState<User | null | undefined>(undefined)
  const [error, setError] = useState('')
  const [ended, setEnded] = useState(false)
  const [loggingOut, setLoggingOut] = useState(false)
  const [logOutError, setLogOutError] = useState('')
  // an answer only counts if nothing newer has happened
  const latest = useRef(0)
  const known = useRef<User | null>(null)
  const change = useCallback((found: User | null) => {
    // the same traveler keeps the same object, so that a check changes nothing on the page
    known.current = found && found.user_id === known.current?.user_id ? known.current : found
    setUser(known.current)
  }, [])

  const check = useCallback(async () => {
    const mine = ++latest.current
    setError('')
    try {
      const found = await loadUser()
      if (latest.current !== mine) return
      if (known.current && !found) setEnded(true)
      change(found)
    } catch (failure) {
      if (latest.current === mine) setError(messageOf(failure))
    }
  }, [change])

  useEffect(() => {
    void check()
    const stop = whenLoginRefused(() => void check())
    // another tab may have logged out, or logged in as someone else
    const returned = () => { if (document.visibilityState === 'visible') void check() }
    document.addEventListener('visibilitychange', returned)
    // two windows side by side stay visible all the time
    window.addEventListener('focus', returned)
    return () => { stop(); document.removeEventListener('visibilitychange', returned); window.removeEventListener('focus', returned) }
  }, [check])

  function enter(entered: User) {
    latest.current++
    setEnded(false)
    setError('')
    setLogOutError('')
    change(entered)
  }

  async function leave() {
    setLoggingOut(true)
    setLogOutError('')
    try {
      await logOut()
      latest.current++
      onLeave()
      setEnded(false)
      change(null)
    } catch (failure) {
      // the cookie still works, so don't pretend
      setLogOutError('You are still logged in. ' + messageOf(failure))
    } finally {
      setLoggingOut(false)
    }
  }

  return { user, error, ended, loggingOut, logOutError, check: () => void check(), enter, leave: () => void leave() }
}

/** Shown until the backend has said who is logged in. */
export function AccountCheck({ error, onRetry }: { error: string; onRetry: () => void }) {
  return <>
    <header className="guide-header"><div className="frame landing-nav"><Brand /></div></header>
    <main className="frame workspace" id="main-content" tabIndex={-1}>
      {error ? <div className="card empty"><Icon name="cloud_off" /><h1>Your login couldn’t be checked</h1>
        <p className="error" role="alert">{error}</p>
        <button type="button" className="button primary" onClick={onRetry}>Try again</button></div>
        : <p className="thinking" role="status"><span className="dots" aria-hidden="true"><i /><i /><i /></span>Checking your login…</p>}
    </main>
  </>
}

type Field = 'full_name' | 'email' | 'password' | 'confirm'
type Entries = Record<Field, string>
type Errors = Partial<Entries>

const labels: Entries = { full_name: 'Full name', email: 'Email', password: 'Password', confirm: 'Confirm password' }
// the same rules as schemas/user.py, which has the last word
const passwordMin = 8
const passwordMax = 128
const email = /^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$/

function readErrors(entries: Entries, creating: boolean): Errors {
  const errors: Errors = {}
  if (creating && !entries.full_name.trim()) errors.full_name = 'Enter your full name.'
  if (!entries.email.trim()) errors.email = 'Enter your email.'
  else if (!email.test(entries.email.trim())) errors.email = 'Enter an email address such as name@example.com.'
  if (!entries.password) errors.password = creating ? 'Choose a password.' : 'Enter your password.'
  else if (creating && entries.password.length < passwordMin) errors.password = 'Use at least ' + passwordMin + ' characters.'
  if (creating && !entries.confirm) errors.confirm = 'Enter the password again.'
  else if (creating && entries.confirm !== entries.password) errors.confirm = 'The two passwords are not the same.'
  return errors
}

/** What the backend refused, next to the field it is about. */
function refusedFields(failure: unknown): Errors {
  if (!(failure instanceof PlannerError)) return {}
  if (failure.status === 409) return { email: failure.detail }
  return Object.fromEntries(failure.fields.filter(({ field }) => field in labels).map(({ field, message }) =>
    [field, labels[field as Field] + ' ' + message.charAt(0).toLowerCase() + message.slice(1).replace(/\.?$/, '.')]))
}

const words = {
  login: { title: 'Welcome back', intro: 'Log in to continue planning your journey.', button: 'Log in', busy: 'Logging in…',
    other: 'New to Travel Planner?', link: 'Create an account', to: '#signup' },
  signup: { title: 'Create your account', intro: 'Plan your trips and keep your bookings in one place.', button: 'Create account', busy: 'Creating your account…',
    other: 'Already have an account?', link: 'Log in', to: '#login' },
}

export function AccountPage({ route, ended, onEnter }: { route: AccountRoute; ended: boolean; onEnter: (user: User) => void }) {
  const creating = route === 'signup'
  const text = words[route]
  const [entries, setEntries] = useState<Entries>({ full_name: '', email: '', password: '', confirm: '' })
  const [errors, setErrors] = useState<Errors>({})
  const [problem, setProblem] = useState('')
  const [busy, setBusy] = useState(false)
  const [visible, setVisible] = useState(false)
  const form = useRef<HTMLFormElement>(null)
  const refused = useRef(false)
  // only after sending: correcting one field must not move the cursor to the next
  useLayoutEffect(() => {
    if (refused.current && !busy) {
      form.current?.querySelector<HTMLElement>('[aria-invalid=true]')?.focus()
      refused.current = false
    }
  }, [errors, busy])

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    const found = readErrors(entries, creating)
    refused.current = true
    setErrors(found)
    setProblem('')
    if (Object.keys(found).length) return
    setBusy(true)
    const login = { email: entries.email.trim(), password: entries.password }
    try {
      onEnter(await (creating ? signUp({ full_name: entries.full_name.trim(), ...login }) : logIn(login)))
    } catch (failure) {
      const fields = refusedFields(failure)
      refused.current = true
      setErrors(fields)
      if (!Object.keys(fields).length) setProblem(messageOf(failure))
      setBusy(false)
    }
  }

  const input = (name: Field, type: string, autoComplete: string, hint?: string) => <div className="field">
    <label htmlFor={'account-' + name}>{labels[name]}</label>
    <input id={'account-' + name} name={name} type={type} autoComplete={autoComplete} value={entries[name]} disabled={busy} required
      maxLength={type === 'email' ? 254 : name === 'full_name' ? 100 : passwordMax} aria-invalid={!!errors[name]}
      aria-describedby={errors[name] ? 'error-' + name : hint ? 'hint-' + name : undefined}
      onChange={event => {
        const { value } = event.target
        setEntries(current => ({ ...current, [name]: value }))
        if (errors[name]) setErrors(current => ({ ...current, [name]: undefined }))
      }} />
    {errors[name] ? <span className="field-error" id={'error-' + name}>{errors[name]}</span>
      : hint && <span className="muted" id={'hint-' + name}>{hint}</span>}
  </div>
  const secret = visible ? 'text' : 'password'

  return <>
    <header className="guide-header"><div className="frame landing-nav"><Brand />
      <nav aria-label="Account navigation"><a href="#home">Home</a><a href={text.to}>{creating ? 'Log in' : 'Sign up'}</a></nav></div></header>
    <main className="frame workspace" id="main-content" tabIndex={-1}>
      <div className="card account-card">
        <div className="account-photo"><img src={photo('amalfi')} alt="" />
          <div><p className="eyebrow">Travel Planner</p><p className="account-quote">Every journey starts with one good plan.</p></div></div>
        <form className="stack account-form" onSubmit={submit} noValidate ref={form} aria-labelledby="account-title">
          <div><h1 id="account-title">{text.title}</h1><p className="intro">{text.intro}</p></div>
          {ended && !problem && <p className="banner" role="status"><Icon name="schedule" /><span>Your login has ended. Please log in again.</span></p>}
          {problem && <p className="banner error" role="alert"><Icon name="error" /><span>{problem}</span></p>}
          {creating && input('full_name', 'text', 'name')}
          {input('email', 'email', creating ? 'email' : 'username')}
          {input('password', secret, creating ? 'new-password' : 'current-password', creating ? 'At least ' + passwordMin + ' characters. A few words work well.' : undefined)}
          {creating && input('confirm', secret, 'new-password')}
          <label className="check"><input type="checkbox" checked={visible} onChange={event => setVisible(event.target.checked)} />Show password{creating && 's'}</label>
          <button className="button primary full" disabled={busy}>{busy ? text.busy : text.button}</button>
          <p className="account-switch">{text.other} <a className="text-link" href={text.to}>{text.link}</a></p>
        </form>
      </div>
    </main>
  </>
}
