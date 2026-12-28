"use client";

import { FormEvent, useState } from "react";
import Link from "next/link";
import { ArrowLeft, ArrowRight, Leaf, LoaderCircle, LockKeyhole, Mail, UserRound } from "lucide-react";
import { api } from "@/lib/api";

export default function RegisterPage() {
  const [name,setName]=useState(""); const [email,setEmail]=useState(""); const [password,setPassword]=useState("");
  const [error,setError]=useState(""); const [busy,setBusy]=useState(false);
  async function submit(event:FormEvent<HTMLFormElement>){event.preventDefault();setError("");setBusy(true);try{await api.register(name.trim(),email.trim(),password);window.location.assign("/dashboard");}catch(err){setError(err instanceof Error?err.message:"Unable to create your account. Please try again.");}finally{setBusy(false);}}
  return <main className="auth-shell">
    <header className="auth-nav"><Link className="brand" href="/"><span className="brand-mark"><Leaf size={18}/></span> ecotrack<span className="brand-version">2.0</span></Link><Link href="/" className="back-link"><ArrowLeft size={15}/> Back to home</Link></header>
    <section className="auth-layout">
      <div className="auth-story"><span className="eyebrow">START WITH ONE SMALL STEP</span><h1>Make better habits <em>feel achievable.</em></h1><p>Build a clearer picture of your footprint and discover practical ways to improve over time.</p><div className="auth-story-note"><Leaf size={17}/> Your journey is personal. Your progress is yours.</div></div>
      <form className="auth-card" onSubmit={submit}>
        <span className="eyebrow">JOIN ECOTRACK</span><h2>Create your account</h2><p className="auth-muted">It only takes a moment to get started.</p>
        <label className="field-label" htmlFor="name">Full name</label><div className="field-wrap"><UserRound size={17}/><input id="name" autoComplete="name" placeholder="Your name" value={name} onChange={e=>setName(e.target.value)} minLength={2} maxLength={100} required/></div>
        <label className="field-label" htmlFor="email">Email address</label><div className="field-wrap"><Mail size={17}/><input id="email" type="email" autoComplete="email" placeholder="you@example.com" value={email} onChange={e=>setEmail(e.target.value)} required/></div>
        <label className="field-label" htmlFor="password">Create password</label><div className="field-wrap"><LockKeyhole size={17}/><input id="password" type="password" autoComplete="new-password" placeholder="At least 10 characters" value={password} onChange={e=>setPassword(e.target.value)} minLength={10} maxLength={128} required/></div>
        <p className="password-hint">Use 10+ characters with uppercase, lowercase, number and special character.</p>
        {error && <p className="form-error" role="alert">{error}</p>}
        <button className="auth-submit" disabled={busy}>{busy?<><LoaderCircle className="spin" size={17}/> Creating account…</>:<>Create account <ArrowRight size={17}/></>}</button>
        <p className="auth-switch">Already have an account? <Link href="/login">Sign in</Link></p>
      </form>
    </section>
    <p className="auth-footnote">EcoTrack uses transparent estimates and identifies unavailable data clearly.</p>
  </main>;
}
