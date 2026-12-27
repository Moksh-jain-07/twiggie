import { useState, useEffect, useRef } from "react"

const API = ""

function authHeaders() {
  const t = sessionStorage.getItem("token")
  return (t ? { Authorization: `Bearer ${t}` } : {}) as Record<string, string>
}

const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"]
const DIETS = [["veg", "Vegetarian"], ["jain", "Jain"], ["eggetarian", "Eggetarian"], ["nonveg", "Non-veg"]]
const ALLERGENS = [["peanut", "Peanut"], ["tree_nut", "Tree nuts"], ["dairy", "Dairy"], ["gluten", "Gluten"], ["egg", "Egg"], ["soy", "Soy"], ["shellfish", "Shellfish"]]

function AuthForm({ mode, onDone, onSwitch }: { mode: "login" | "signup"; onDone: () => void; onSwitch: () => void }) {
  const [email, setEmail] = useState("")
  const [password, setPassword] = useState("")
  const [msg, setMsg] = useState("")
  const [busy, setBusy] = useState(false)
  const signup = mode === "signup"
  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true); setMsg("")
    try {
      const r = await fetch(`${API}/api/${mode}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, password }) })
      if (!r.ok) { setMsg(signup ? "That email may already have an account. Try logging in." : "Email or password is incorrect."); return }
      const d = await r.json()
      sessionStorage.setItem("token", d.token)
      onDone()
    } catch {
      setMsg("Could not reach the server. Try again in a minute.")
    } finally { setBusy(false) }
  }
  return (
    <div className="auth">
      <section className="hero">
        <div className="brand">Twiggy <b>Genie</b></div>
        <h1>Say what you're craving. Genie finds it.</h1>
        <p>It keeps to your diet, skips your allergens, and never orders until you say yes.</p>
        <div className="sample">“Something spicy under ₹300, no peanuts”</div>
      </section>
      <form onSubmit={submit} className="card">
        <h2>{signup ? "Create your account" : "Welcome back"}</h2>
        <label>Email<input type="email" required value={email} onChange={e => setEmail(e.target.value)} /></label>
        <label>Password<input type="password" required value={password} onChange={e => setPassword(e.target.value)} /></label>
        <button className="primary" disabled={busy}>{busy ? "Please wait…" : signup ? "Create account" : "Log in"}</button>
        {msg && <p className="err" role="alert">{msg}</p>}
        <button type="button" className="link" onClick={onSwitch}>{signup ? "I already have an account" : "Create an account"}</button>
      </form>
    </div>
  )
}

type Profile = { address?: string | null; lat?: number | null; lng?: number | null; city?: string | null; diet?: string | null; allergens?: string[] | null; default_budget?: number | null };

function ProfilePage() {
  const [p, setP] = useState<Profile>({})
  const [msg, setMsg] = useState("")
  useEffect(() => {
    fetch(`${API}/api/profile`, { headers: authHeaders() })
      .then(r => r.json()).then(setP).catch(() => setMsg("Could not load your profile."));
  }, []);
  async function save(e: React.FormEvent) {
    e.preventDefault();
    const r = await fetch(`${API}/api/profile`, { method: "PUT", headers: { "Content-Type": "application/json", ...authHeaders() }, body: JSON.stringify(p) });
    if (!r.ok) { setMsg("Could not save. Check the fields and try again."); return; }
    setP(await r.json());
    setMsg("Saved. You're ready to order.");
  }
  function set<K extends keyof Profile>(k: K, v: Profile[K]) {
    setP(prev => ({ ...prev, [k]: v })); setMsg("")
  }
  const chosen = p.allergens ?? []
  return (
    <form onSubmit={save} className="card profile">
      <h2>Your food rules</h2>
      <label>City
        <select required value={p.city ?? ""} onChange={e => set("city", e.target.value)}>
          <option value="" disabled>Choose a city</option>
          {CITIES.map(c => <option key={c}>{c}</option>)}
        </select>
      </label>
      <label>Delivery address<input value={p.address ?? ""} onChange={e => set("address", e.target.value)} /></label>
      <fieldset><legend>Diet</legend>
        {DIETS.map(([v, l]) => <button type="button" key={v} className="chip" aria-pressed={p.diet === v} onClick={() => set("diet", v)}>{l}</button>)}
      </fieldset>
      <fieldset><legend>Never include</legend>
        {ALLERGENS.map(([v, l]) => <button type="button" key={v} className="chip danger" aria-pressed={chosen.includes(v)} onClick={() => set("allergens", chosen.includes(v) ? chosen.filter(x => x !== v) : [...chosen, v])}>{l}</button>)}
      </fieldset>
      <label>Usual budget (₹)<input type="number" min="0" value={p.default_budget ?? ""} onChange={e => set("default_budget", e.target.value ? Number(e.target.value) : null)} /></label>
      <button className="primary">Save</button>
      {msg && <p role="status">{msg}</p>}
    </form>
  );
}

type CartItem = { dish_id: string; name: string; price: number; quantity: number }
type Cart = { restaurant_id: string | null; items: CartItem[]; total: number; eta_minutes: number | null }

function CartPanel({ cart }: { cart: Cart }) {
  const items = cart.items ?? []
  return (
    <div className="ticket">
      <h3>Your order</h3>
      {items.length === 0 ? <p className="muted">Nothing here yet. Ask Genie for a dish.</p> : <>
        <ul>{items.map(i => <li key={i.dish_id}><span>{i.quantity}× {i.name}</span><span>₹{i.price * i.quantity}</span></li>)}</ul>
        <div className="total"><span>Total</span><span>₹{cart.total}</span></div>
        {cart.eta_minutes != null && <p className="muted">Arrives in about {cart.eta_minutes} min</p>}
      </>}
    </div>
  );
}

function PreviewPanel({ preview, cart, onConfirm, onDismiss }: { preview: any; cart: Cart | null; onConfirm: () => void; onDismiss: () => void }) {
  if (preview.error) return <div className="box warnbox">This order can't go ahead: {String(preview.error).replace(/_/g, " ").toLowerCase()}.</div>
  const name = (id: string) => cart?.items?.find(i => i.dish_id === id)?.name ?? id
  return (
    <div className="box confirm">
      <h3>{preview.needs_second_confirmation ? "Large order. Confirm once more?" : "Ready to place this order?"}</h3>
      <ul>{(preview.items ?? []).map((i: any, idx: number) => <li key={idx}>{i.quantity}× {name(i.dish_id)}</li>)}</ul>
      <p className="big">₹{preview.total}</p>
      {preview.eta_minutes != null && <p>Arrives in about {preview.eta_minutes} min</p>}
      {preview.warning && <p className="warn">{preview.warning}</p>}
      <button className="primary" onClick={onConfirm}>{preview.needs_second_confirmation ? "Confirm again" : "Confirm order"}</button>
      <button type="button" className="link" onClick={onDismiss}>Not yet</button>
    </div>
  );
}

const STEPS = [["PLACED", "Placed"], ["ACCEPTED", "Accepted"], ["PREPARING", "Preparing"], ["OUT_FOR_DELIVERY", "On the way"], ["DELIVERED", "Delivered"]]

function OrderPanel({ order }: { order: any }) {
  const at = STEPS.findIndex(s => s[0] === order.status)
  return (
    <div className="box">
      <h3>Order #{order.id}</h3>
      {order.status === "CANCELLED" ? <p>Cancelled</p> :
        <ol className="steps">{STEPS.map(([k, l], i) => <li key={k} className={i <= at ? "done" : ""} aria-current={i === at ? "step" : undefined}>{l}</li>)}</ol>}
    </div>
  );
}

function Chat() {
  const token = sessionStorage.getItem("token") ?? ""
  const [input, setInput] = useState("")
  const [error, setError] = useState("")
  const [streaming, setStreaming] = useState(false)
  const [messages, setMessages] = useState<{ role: "user" | "assistant"; content: string }[]>([])
  const [trace, setTrace] = useState<{ id: string; name: string; args: unknown; result: string | null }[]>([])
  const [cart, setCart] = useState<Cart | null>(null)
  const [preview, setPreview] = useState<any>(null)
  const [order, setOrder] = useState<{ id: number; status: string; events: Array<{ status: string; created_at: string }> } | null>(null)
  const curRef = useRef<number | null>(null)
  const pendingRef = useRef<string | null>(null)
  const endRef = useRef<HTMLDivElement>(null)

  const scroll = () => { endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" }) }
  useEffect(() => { scroll() }, [messages, trace, cart, preview, order])

  useEffect(() => {
    fetch(`${API}/api/cart`, { headers: authHeaders() })
      .then(r => r.ok ? (r.json() as Promise<Cart | null>) : null)
      .then(setCart).catch(() => {})
  }, [])

  function handleEvent(name: string, payload: any) {
    switch (name) {
      case "token": {
        const t = typeof payload === "string" ? payload : ""
        setMessages(prev => {
          const next = prev.slice()
          if (curRef.current === null) {
            next.push({ role: "assistant", content: "" })
            curRef.current = next.length - 1
          }
          const last = next[curRef.current!]
          next[curRef.current!] = { role: last.role, content: last.content + t }
          return next
        })
        break
      }
      case "tool_call": {
        curRef.current = null
        pendingRef.current = payload.id
        setTrace(prev => [...prev, { id: payload.id, name: payload.name, args: payload.args, result: null }])
        break
      }
      case "tool_result": {
        setTrace(prev => prev.map(t => t.id === pendingRef.current ? { ...t, result: String(payload.text ?? "") } : t))
        pendingRef.current = null
        break
      }
      case "cart":
        setCart(payload)
        break
      case "preview":
        setPreview(payload)
        break
      case "done": {
        const reply = typeof payload.reply === "string" ? payload.reply : ""
        if (reply && curRef.current === null) {
          setMessages(prev => [...prev, { role: "assistant", content: reply }])
        }
        curRef.current = null
        if (payload.order_id) {
          startOrderStream(Number(payload.order_id))
        }
        break
      }
    }
  }

  function readSSE(reader: ReadableStreamDefaultReader<Uint8Array>, onEvent: (name: string, payload: any) => void) {
    return (async () => {
      const dec = new TextDecoder()
      let buf = ""
      let eventName = ""
      let data = ""
      const flush = () => {
        const d = data.trim()
        if (!d) return
        let payload: any = null
        try { payload = JSON.parse(d) } catch { payload = d }
        onEvent(eventName, payload)
        eventName = ""
        data = ""
      }
      while (true) {
        const { value, done } = await reader.read()
        if (done) break
        buf += dec.decode(value, { stream: true })
        const parts = buf.split("\n\n")
        buf = parts.pop() ?? ""
        for (const part of parts) {
          for (const line of part.split("\n")) {
            if (line.startsWith("event: ")) eventName = line.slice(7)
            else if (line.startsWith("data: ")) data += line.slice(6) + "\n"
          }
          flush()
        }
      }
      for (const line of buf.split("\n")) {
        if (line.startsWith("event: ")) eventName = line.slice(7)
        else if (line.startsWith("data: ")) data += line.slice(6) + "\n"
      }
      flush()
    })()
  }

  async function postChat(message: string, confirm: boolean) {
    setError("")
    setStreaming(true)
    curRef.current = null
    if (message) {
      setMessages(prev => [...prev, { role: "user", content: message }])
    }
    try {
      const r = await fetch(`${API}/api/chat`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ message, confirm }),
      })
      if (!r.ok || !r.body) {
        setError("Chat failed (" + r.status + ")")
        setStreaming(false)
        return
      }
      await readSSE(r.body.getReader(), handleEvent)
    } catch (e) {
      setError("Stream error")
    } finally {
      setStreaming(false)
    }
  }

  function startOrderStream(orderId: number) {
    setOrder(null)
    ;(async () => {
      try {
        const r = await fetch(`${API}/api/orders/${orderId}/stream`, { headers: { Authorization: `Bearer ${token}` } })
        if (!r.ok || !r.body) return
        await readSSE(r.body.getReader(), (_name, p) => {
          if (p && p.status) {
            setOrder(o => {
              const events = (o ? o.events : []).slice()
              events.push({ status: p.status, created_at: p.created_at })
              return { id: p.id, status: p.status, events }
            })
          }
        })
      } catch {}
    })()
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    if (!input.trim()) return
    await postChat(input, false)
    setInput("")
  }

  function confirmOrder() {
    setPreview(null)
    postChat("", true)
  }

  const ideas = ["Something spicy under ₹300", "A light veg lunch", "Dessert under ₹150", "Chicken biryani for two"]
  const label: Record<string, string> = { search_restaurants: "Searched restaurants", get_menu: "Read a menu", add_to_cart: "Updated your cart", view_cart: "Checked your cart", preview_order: "Prepared the preview", place_order: "Placed the order", track_order: "Tracked your order", cancel_order: "Cancelled the order" }

  return (
    <div className="chat">
      <main>
        <div className="messages" aria-live="polite">
          {messages.length === 0 && <div className="empty">
            <h1>What are you hungry for?</h1>
            <div>{ideas.map(t => <button key={t} className="chip" disabled={streaming} onClick={() => postChat(t, false)}>{t}</button>)}</div>
          </div>}
          {messages.map((m, i) => <div key={i} className={"msg " + m.role}>{m.content}</div>)}
          {streaming && <div className="msg assistant typing" aria-label="Genie is working"><i /><i /><i /></div>}
          <div ref={endRef} />
        </div>
        <form onSubmit={submit} className="composer">
          <input value={input} onChange={e => setInput(e.target.value)} placeholder="Tell Genie what you want" aria-label="Message" disabled={streaming} />
          <button className="primary" disabled={streaming || !input.trim()}>Send</button>
        </form>
        {error && <p className="err" role="alert">{error}</p>}
      </main>
      <aside>
        {preview && <PreviewPanel preview={preview} cart={cart} onConfirm={confirmOrder} onDismiss={() => setPreview(null)} />}
        {order && <OrderPanel order={order} />}
        {cart && <CartPanel cart={cart} />}
        {trace.length > 0 && <details className="trace">
          <summary>What Genie did ({trace.length})</summary>
          {trace.map(t => (
            <details key={t.id}>
              <summary>{label[t.name] ?? t.name}</summary>
              <pre>{t.name} {JSON.stringify(t.args, null, 2)}</pre>
              {t.result !== null && <pre>{t.result}</pre>}
            </details>
          ))}
        </details>}
      </aside>
    </div>
  )
}

export default function App() {
  const [page, setPage] = useState(sessionStorage.getItem("token") ? "chat" : "login")
  if (page === "signup") return <AuthForm key="s" mode="signup" onDone={() => setPage("profile")} onSwitch={() => setPage("login")} />
  if (page === "login") return <AuthForm key="l" mode="login" onDone={() => setPage("chat")} onSwitch={() => setPage("signup")} />
  return (
    <div className="app">
      <nav>
        <div className="brand">Twiggy <b>Genie</b></div>
        <button aria-current={page === "chat"} onClick={() => setPage("chat")}>Order</button>
        <button aria-current={page === "profile"} onClick={() => setPage("profile")}>Profile</button>
        <button onClick={() => { sessionStorage.removeItem("token"); setPage("login") }}>Log out</button>
      </nav>
      {page === "profile" ? <ProfilePage /> : <Chat />}
    </div>
  );
}
