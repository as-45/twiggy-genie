import { useCallback, useEffect, useState } from "react";
import { api, AuthError, getToken, setToken } from "./api.js";
import AuthPage from "./components/AuthPage.jsx";
import Chat from "./components/Chat.jsx";
import CartPanel from "./components/CartPanel.jsx";
import OrdersPanel from "./components/OrdersPanel.jsx";
import ProfilePanel from "./components/ProfilePanel.jsx";

export default function App() {
  const [me, setMe] = useState(null);          // the logged-in user, from GET /api/me
  const [loading, setLoading] = useState(!!getToken());
  const [cartTick, setCartTick] = useState(0); // bump this to make the cart and orders reload
  const [chatKey, setChatKey] = useState(0);   // bump this to reload the chat ("New chat")

  const logout = useCallback(() => { setToken(""); setMe(null); }, []);

  // Any AuthError (expired or bad token) sends the user back to the login page.
  const onError = useCallback((err) => { if (err instanceof AuthError) logout(); }, [logout]);

  const loadMe = useCallback(async () => {
    try { setMe(await api("/api/me")); } catch (err) { onError(err); logout(); }
    setLoading(false);
  }, [onError, logout]);

  useEffect(() => { if (getToken()) loadMe(); }, [loadMe]);

  const newChat = async () => {
    try { await api("/api/chat/history", { method: "DELETE" }); setChatKey((k) => k + 1); }
    catch (err) { onError(err); }
  };

  if (loading) return <div className="center muted">Loading…</div>;

  return (
    <>
      <header>
        <h1>Twiggy <span>Genie</span></h1>
        {me && (
          <>
            <span className="who">{me.email || "Test user"}</span>
            <button onClick={newChat} title="Start a new conversation (cart and orders stay)">New chat</button>
            <button onClick={logout}>Log out</button>
          </>
        )}
      </header>

      {!me ? (
        <AuthPage onLoggedIn={(token) => { setToken(token); setLoading(true); loadMe(); }} />
      ) : (
        <main className="layout">
          <Chat key={chatKey} onCartChanged={() => setCartTick((t) => t + 1)} onError={onError} />
          <aside>
            <CartPanel tick={cartTick} onError={onError} />
            <ProfilePanel profile={me.profile} />
            <OrdersPanel tick={cartTick} onError={onError} />
          </aside>
        </main>
      )}
    </>
  );
}