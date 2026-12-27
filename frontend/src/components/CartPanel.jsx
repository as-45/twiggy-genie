import { useEffect, useState } from "react";
import { api, rupees } from "../api.js";

// The live cart. Reloads whenever `tick` changes (Genie changed the cart) and flashes.
export default function CartPanel({ tick, onError }) {
  const [cart, setCart] = useState(null);
  const [flash, setFlash] = useState(false);

  useEffect(() => {
    api("/api/cart").then((c) => {
      setCart(c);
      if (tick > 0) { setFlash(true); setTimeout(() => setFlash(false), 900); }
    }).catch(onError);
  }, [tick, onError]);

  return (
    <div className={"card" + (flash ? " flash" : "")}>
      <h2>Your cart <span className="pill">{cart?.restaurant?.name || ""}</span></h2>
      {!cart || !cart.items.length ? <p className="muted">Empty</p> : (
        <>
          {cart.items.map((i) => (
            <div className="line" key={i.dish_id}><span>{i.name} × {i.quantity}</span><span>{rupees(i.line_total)}</span></div>
          ))}
          <div className="line muted"><span>Delivery</span><span>{rupees(cart.delivery_fee)}</span></div>
          <div className="line total"><span>Total</span><span>{rupees(cart.total)}</span></div>
          <div className="muted">
            Arrives in about {cart.eta_minutes} min · budget {rupees(cart.budget)} {cart.within_budget ? "✓" : "— over budget"}
          </div>
          {cart.above_high_value_limit && <div className="warn">Above ₹2,000: Genie will ask you to confirm twice.</div>}
          {cart.warnings.map((w) => <div className="warn" key={w}>{w}</div>)}
        </>
      )}
    </div>
  );
}