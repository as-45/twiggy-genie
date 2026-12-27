import { useCallback, useEffect, useState } from "react";
import { api, rupees } from "../api.js";

// Recent orders with a progress bar. Reloads on `tick` and every 20 seconds,
// so you can watch an order move PLACED -> ACCEPTED -> ... -> DELIVERED.
export default function OrdersPanel({ tick, onError }) {
  const [orders, setOrders] = useState([]);

  const load = useCallback(() => api("/api/orders").then((d) => setOrders(d.orders)).catch(onError), [onError]);

  useEffect(() => { load(); }, [tick, load]);
  useEffect(() => { const id = setInterval(load, 20000); return () => clearInterval(id); }, [load]);

  return (
    <div className="card">
      <h2>Orders <button className="small" onClick={load}>Refresh</button></h2>
      {!orders.length ? <p className="muted">No orders yet</p> : orders.slice(0, 5).map((o) => (
        <div className="order" key={o.order_id}>
          <div className="line"><span>{o.restaurant.name}</span><span>{rupees(o.total)}</span></div>
          <span className="status">{o.status.replaceAll("_", " ")}</span> <span className="muted">{o.order_id}</span>
          <div className="steps">
            {o.timeline.map((s) => <i key={s.status} className={s.done ? "done" : ""} title={s.status} />)}
          </div>
        </div>
      ))}
    </div>
  );
}