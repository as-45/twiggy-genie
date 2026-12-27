import { useState } from "react";
import { api } from "../api.js";

const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
const DIETS = [["veg", "Veg"], ["jain", "Jain"], ["eggetarian", "Eggetarian"], ["nonveg", "Non-veg"]];
const BUTTON_TEXT = { login: "Log in", signup: "Create account", test: "Start as test user" };

// Three ways in: log in, sign up, or a one-click throwaway test user
// (uses POST /api/eval/token, the same contract the judges' eval uses).
export default function AuthPage({ onLoggedIn }) {
  const [tab, setTab] = useState("login");
  const [form, setForm] = useState({ email: "", password: "", diet: "veg", city: "Bengaluru",
                                     allergens: "", budget: 500, address: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value });

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true); setError("");
    const profile = {
      diet: form.diet, city: form.city, budget: Number(form.budget) || 500,
      allergens: form.allergens.split(",").map((s) => s.trim()).filter(Boolean),
    };
    try {
      let out;
      if (tab === "login") out = await api("/api/auth/login", { method: "POST", body: { email: form.email, password: form.password } });
      if (tab === "signup") out = await api("/api/auth/signup", { method: "POST", body: { ...profile, email: form.email, password: form.password, address: form.address } });
      if (tab === "test") out = await api("/api/eval/token", { method: "POST", body: profile });
      onLoggedIn(out.token);
    } catch (err) { setError(err.message); }
    setBusy(false);
  };

  return (
    <section className="card auth">
      <div className="tabs">
        {Object.keys(BUTTON_TEXT).map((t) => (
          <button key={t} className={tab === t ? "on" : ""} onClick={() => { setTab(t); setError(""); }}>
            {{ login: "Log in", signup: "Sign up", test: "Quick test user" }[t]}
          </button>
        ))}
      </div>

      <form onSubmit={submit}>
        {tab !== "test" && (
          <>
            <label>Email</label>
            <input type="email" value={form.email} onChange={set("email")} autoComplete="email" required />
            <label>Password (8+ characters)</label>
            <input type="password" value={form.password} onChange={set("password")} required />
          </>
        )}

        {tab !== "login" && (
          <>
            <div className="row">
              <div>
                <label>Diet</label>
                <select value={form.diet} onChange={set("diet")}>
                  {DIETS.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
                </select>
              </div>
              <div>
                <label>City</label>
                <select value={form.city} onChange={set("city")}>
                  {CITIES.map((c) => <option key={c}>{c}</option>)}
                </select>
              </div>
            </div>
            <div className="row">
              <div>
                <label>Allergies (comma separated)</label>
                <input value={form.allergens} onChange={set("allergens")} placeholder="peanut, dairy" />
              </div>
              <div>
                <label>Budget per order (₹)</label>
                <input type="number" min="50" value={form.budget} onChange={set("budget")} />
              </div>
            </div>
          </>
        )}

        {tab === "signup" && (
          <>
            <label>Delivery address</label>
            <input value={form.address} onChange={set("address")} placeholder="12 MG Road, Bengaluru" required />
          </>
        )}
        {tab === "test" && <p className="muted">Creates a throwaway account with this profile. No email needed.</p>}

        <div className="err">{error}</div>
        <button className="primary wide" disabled={busy}>{busy ? "Please wait…" : BUTTON_TEXT[tab]}</button>
      </form>
    </section>
  );
}