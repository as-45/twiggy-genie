import { useEffect, useRef, useState } from "react";
import { api, streamChat } from "../api.js";

const EXAMPLES = ["Something spicy under ₹300", "Paneer for 2 people", "Make it two",
                  "Order it", "Yes", "Track my order", "Cancel my order"];

// Shown on an empty chat: one click sends the request.
const STARTERS = [
  { icon: "🌶️", title: "Spicy under ₹300", text: "Something spicy under ₹300 that arrives in 30 minutes" },
  { icon: "🥗", title: "Light & healthy", text: "Suggest a light, healthy lunch" },
  { icon: "🎉", title: "Party order", text: "Paneer dishes for 4 people" },
  { icon: "📍", title: "Track an order", text: "Track my order" },
];

// Plain-words labels for each tool, so the trace reads like a story.
const TOOL_LABELS = {
  search_restaurants: ["🔍", "Searched restaurants"],
  get_menu: ["📋", "Opened the menu"],
  add_to_cart: ["🛒", "Added to cart"],
  update_cart_item: ["✏️", "Updated the cart"],
  view_cart: ["👀", "Checked the cart"],
  preview_order: ["🧾", "Prepared the bill"],
  place_order: ["✅", "Placed the order"],
  track_order: ["📍", "Tracked the order"],
  cancel_order: ["✖️", "Cancelled the order"],
};

// A short summary of a successful result, e.g. "3 restaurants found" or "₹481".
function summary(name, r) {
  if (!r) return "";
  if (name === "search_restaurants") return r.count ? `${r.count} restaurant${r.count > 1 ? "s" : ""} found` : "nothing safe found";
  if (name === "preview_order" || name === "add_to_cart" || name === "update_cart_item" || name === "view_cart")
    return r.total ? `total ₹${r.total}` : "";
  if (name === "place_order" || name === "track_order") return r.status ? r.status.replaceAll("_", " ") : "";
  return "";
}

// Genie writes **bold**; show it as bold without allowing any other HTML.
function Bold({ text }) {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? <b key={i}>{part.slice(2, -2)}</b> : part);
}

// One step of the tool trace: plain words first, the raw call and result behind "details".
function ToolLine({ item }) {
  const [icon, label] = TOOL_LABELS[item.name] || ["⚙️", item.name];
  const waiting = item.result === undefined;
  return (
    <div className={"step" + (waiting ? " waiting" : item.ok ? " good" : " failed")}>
      <div className="step-head">
        <span className="step-icon">{icon}</span>
        <span className="step-label">{label}</span>
        {waiting ? <span className="dots small"><i /><i /><i /></span>
          : item.ok ? <span className="chip ok">✓ {summary(item.name, item.result) || "done"}</span>
          : <span className="chip bad">✗ {item.blockedByGate ? "blocked: needs your confirmation" : item.code}</span>}
        <span className="step-provider">{item.provider}</span>
      </div>
      {!waiting && (
        <details>
          <summary>details</summary>
          <pre>{`${item.name}(${JSON.stringify(item.arguments)})\n\n${JSON.stringify(item.result, null, 1) ?? ""}`}</pre>
        </details>
      )}
    </div>
  );
}

function Welcome({ onPick, busy }) {
  return (
    <div className="welcome">
      <div className="welcome-icon">🧞</div>
      <h2>What are you craving today?</h2>
      <p className="muted">I check your diet, allergies and budget on every dish, and I never order without your yes.</p>
      <div className="starters">
        {STARTERS.map((s) => (
          <button key={s.title} className="starter" disabled={busy} onClick={() => onPick(s.text)}>
            <span className="starter-icon">{s.icon}</span>
            <b>{s.title}</b>
            <span className="muted">{s.text}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

export default function Chat({ onCartChanged, onError }) {
  const [items, setItems] = useState([]);   // everything shown in the chat, in order
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const logRef = useRef(null);

  // Show the saved conversation when the page opens.
  useEffect(() => {
    api("/api/chat/history").then(({ messages }) => {
      const shown = [];
      for (const m of messages.slice(-30)) {
        if (m.role === "user") shown.push({ kind: "user", text: m.content });
        else {
          for (const a of m.actions || []) shown.push({ kind: "tool", name: a.name, arguments: a.args, provider: a.provider, ok: a.ok, code: a.code, blockedByGate: a.blocked_by_gate, result: null });
          shown.push({ kind: "genie", text: m.content });
        }
      }
      setItems(shown);
    }).catch(onError);
  }, [onError]);

  // Keep the newest message in view.
  useEffect(() => { logRef.current?.scrollTo(0, logRef.current.scrollHeight); }, [items]);

  const add = (item) => setItems((list) => [...list, item]);
  // Fill in the result of the most recent tool call that has none yet.
  const finishTool = (ev) => setItems((list) => {
    const copy = [...list];
    for (let i = copy.length - 1; i >= 0; i--) {
      if (copy[i].kind === "tool" && copy[i].result === undefined) {
        copy[i] = { ...copy[i], ok: ev.ok, code: ev.code, blockedByGate: ev.blocked_by_gate, result: ev.result };
        break;
      }
    }
    return copy;
  });

  const send = async (message) => {
    message = message.trim();
    if (!message || busy) return;
    setBusy(true); setText("");
    add({ kind: "user", text: message });
    add({ kind: "thinking" });
    const dropThinking = () => setItems((list) => list.filter((i) => i.kind !== "thinking"));
    try {
      await streamChat(message, (ev) => {
        dropThinking();
        if (ev.type === "tool_call") add({ kind: "tool", name: ev.name, arguments: ev.arguments, provider: ev.provider });
        else if (ev.type === "tool_result") { finishTool(ev); if (ev.cart_changed) onCartChanged(); }
        else if (ev.type === "provider_switch") add({ kind: "switch", text: `⇄ Switched to backup model ${ev.now} (${ev.failed.join(", ")})` });
        else if (ev.type === "error") add({ kind: "error", text: ev.message });
        else if (ev.type === "message") add({ kind: "genie", text: ev.text });
        else if (ev.type === "done") {
          const u = ev.usage;
          add({ kind: "meta", text: `${ev.tool_calls} tool calls · ${u.llm_calls} LLM calls · ${u.input_tokens + u.output_tokens} tokens · ${(u.llm_ms / 1000).toFixed(1)}s · ${ev.providers.join("/")}` });
        }
        // While Genie is still working after a step, show the typing dots again.
        if (ev.type === "tool_result") add({ kind: "thinking" });
      });
    } catch (err) {
      add({ kind: "error", text: err.message });
      onError(err);
    }
    dropThinking();
    setBusy(false);
    onCartChanged(); // one last refresh, in case anything changed
  };

  return (
    <section className="chat">
      <div className="log" ref={logRef}>
        {items.length === 0 && <Welcome onPick={send} busy={busy} />}
        {items.map((item, i) => {
          if (item.kind === "user") return <div key={i} className="msg user">{item.text}</div>;
          if (item.kind === "genie") return <div key={i} className="msg genie"><Bold text={item.text} /></div>;
          if (item.kind === "tool") return <ToolLine key={i} item={item} />;
          if (item.kind === "thinking") return <div key={i} className="typing"><span className="dots"><i /><i /><i /></span></div>;
          if (item.kind === "switch") return <div key={i} className="note sw">{item.text}</div>;
          if (item.kind === "error") return <div key={i} className="note bad">{item.text}</div>;
          return <div key={i} className="meta">{item.text}</div>;
        })}
      </div>

      <form className="composer" onSubmit={(e) => { e.preventDefault(); send(text); }}>
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Tell Genie what you're craving…"
               maxLength={2000} autoFocus />
        <button className="primary" disabled={busy}>Send</button>
      </form>
      <div className="chips">
        {EXAMPLES.map((ex) => <button key={ex} type="button" disabled={busy} onClick={() => send(ex)}>{ex}</button>)}
      </div>
    </section>
  );
}