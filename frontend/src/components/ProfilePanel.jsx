import { rupees } from "../api.js";

export default function ProfilePanel({ profile: p }) {
  return (
    <div className="card">
      <h2>Profile</h2>
      <div className="muted">
        {p.diet} · {p.city} · budget {rupees(p.default_budget)}<br />
        Allergies: {p.allergens.join(", ") || "none"}<br />
        Delivers to: {p.address}
      </div>
      {p.unverified_allergens.length > 0 && (
        <div className="warn">
          Not labelled in our data: {p.unverified_allergens.join(", ")}. Please double-check dishes.
        </div>
      )}
    </div>
  );
}