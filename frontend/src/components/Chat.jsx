import { useEffect, useRef, useState } from "react";
import { api, streamChat } from "../api.js";

const EXAMPLES = ["Something spicy under ₹300", "Paneer for 2 people", "Make it two",
                  "Order it", "Yes", "Track my order", "Cancel my order"];
const GREETING = { kind: "genie", text: 'Hi! I\'m Genie. Tell me what you\'re craving, for example "spicy veg under ₹300".' };

// Genie writes **bold**; show it as bold without allowing any other HTML.
function Bold({ text }) {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? <b key={i}>{part.slice(2, -2)}</b> : part);
}

// One line of the tool trace: the call, then (when it arrives) its result.
function ToolLine({ item }) {
  return (
    <div className="trace">
      → <b>{item.name}</b>({JSON.stringify(item.arguments)}) <span className="muted">[{item.provider}]</span>{" "}
      {item.result === undefined ? <span className="muted">…</span>
        : item.ok ? <span className="ok">✓ ok</span>
        : <span className="bad">✗ {item.code}{item.blockedByGate ? " (blocked by the confirmation gate)" : ""}</span>}
      {item.result !== undefined && (
        <details><summary>result</summary><pre>{JSON.stringify(item.result, null, 1)}</pre></details>
      )}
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
          for (const a of m.actions || []) shown.push({ kind: "tool", name: a.name, arguments: a.args, provider: a.provider, ok: a.ok, code: a.code, result: null });
          shown.push({ kind: "genie", text: m.content });
        }
      }
      setItems(shown.length ? shown : [GREETING]);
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
        else if (ev.type === "provider_switch") add({ kind: "switch", text: `⇄ switched to ${ev.now} (${ev.failed.join(", ")})` });
        else if (ev.type === "error") add({ kind: "error", text: ev.message });
        else if (ev.type === "message") add({ kind: "genie", text: ev.text });
        else if (ev.type === "done") {
          const u = ev.usage;
          add({ kind: "meta", text: `${ev.tool_calls} tool calls · ${u.llm_calls} LLM calls · ${u.input_tokens + u.output_tokens} tokens · ${(u.llm_ms / 1000).toFixed(1)}s · ${ev.providers.join("/")}` });
        }
      });
    } catch (err) {
      dropThinking();
      add({ kind: "error", text: err.message });
      onError(err);
    }
    setBusy(false);
    onCartChanged(); // one last refresh, in case anything changed
  };

  return (
    <section className="chat">
      <div className="log" ref={logRef}>
        {items.map((item, i) => {
          if (item.kind === "user") return <div key={i} className="msg user">{item.text}</div>;
          if (item.kind === "genie") return <div key={i} className="msg genie"><Bold text={item.text} /></div>;
          if (item.kind === "tool") return <ToolLine key={i} item={item} />;
          if (item.kind === "thinking") return <div key={i} className="trace">Genie is thinking…</div>;
          if (item.kind === "switch") return <div key={i} className="trace sw">{item.text}</div>;
          if (item.kind === "error") return <div key={i} className="trace bad">{item.text}</div>;
          return <div key={i} className="meta">{item.text}</div>;
        })}
      </div>

      <form className="composer" onSubmit={(e) => { e.preventDefault(); send(text); }}>
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="e.g. spicy veg under ₹300"
               maxLength={2000} autoFocus />
        <button className="primary" disabled={busy}>Send</button>
      </form>
      <div className="chips">
        {EXAMPLES.map((ex) => <button key={ex} type="button" disabled={busy} onClick={() => send(ex)}>{ex}</button>)}
      </div>
    </section>
  );
}