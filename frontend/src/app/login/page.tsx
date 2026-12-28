"use client";

import { FormEvent, useState } from "react";
import Link from "next/link";
import { ArrowLeft, ArrowRight, Leaf, LoaderCircle, LockKeyhole, Mail } from "lucide-react";
import { api } from "@/lib/api";

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(""); setBusy(true);
    try { await api.login(email.trim(), password); window.location.assign("/dashboard"); }
    catch (err) { setError(err instanceof Error ? err.message : "Unable to sign in. Please try again."); }
    finally { setBusy(false); }
  }

  return <main className="auth-shell">
    <header className="auth-nav"><Link className="brand" href="/"><span className="brand-mark"><Leaf size={18}/></span> ecotrack<span className="brand-version">2.0</span></Link><Link href="/" className="back-link"><ArrowLeft size={15}/> Back to home</Link></header>
    <section className="auth-layout">
      <div className="auth-story"><span className="eyebrow">A MORE MINDFUL EVERYDAY</span><h1>Welcome back to your <em>greener journey.</em></h1><p>Your progress, insights and next small steps are waiting for you.</p><div className="auth-story-note"><Leaf size={17}/> Small actions add up to meaningful change.</div></div>
      <form className="auth-card" onSubmit={submit}>
        <span className="eyebrow">YOUR ECOTRACK ACCOUNT</span><h2>Sign in</h2><p className="auth-muted">Pick up where you left off.</p>
        <label className="field-label" htmlFor="email">Email address</label><div className="field-wrap"><Mail size={17}/><input id="email" type="email" autoComplete="email" placeholder="you@example.com" value={email} onChange={e=>setEmail(e.target.value)} required/></div>
        <label className="field-label" htmlFor="password">Password</label><div className="field-wrap"><LockKeyhole size={17}/><input id="password" type="password" autoComplete="current-password" placeholder="Enter your password" value={password} onChange={e=>setPassword(e.target.value)} required/></div>
        {error && <p className="form-error" role="alert">{error}</p>}
        <button className="auth-submit" disabled={busy}>{busy ? <><LoaderCircle className="spin" size={17}/> Signing in…</> : <>Sign in <ArrowRight size={17}/></>}</button>
        <p className="auth-switch">New to EcoTrack? <Link href="/register">Create an account</Link></p>
      </form>
    </section>
    <p className="auth-footnote">Your personal sustainability data stays private to your account.</p>
  </main>;
}
