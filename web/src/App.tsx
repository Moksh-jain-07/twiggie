import { useState, useEffect, useRef } from "react"

const API = ""

function authHeaders() {
  const t = sessionStorage.getItem("token")
  return (t ? { Authorization: `Bearer ${t}` } : {}) as Record<string, string>
}

function Signup({ onDone }: { onDone: () => void }) {
  const [email, setEmail] = useState("")
  const [password, setPassword] = useState("")
  const [msg, setMsg] = useState("")
  async function submit(e: React.FormEvent) {
    e.preventDefault()
    const r = await fetch(`${API}/api/signup`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, password }) })
    if (!r.ok) { setMsg("Signup failed"); return; }
    const d = await r.json()
    sessionStorage.setItem("token", d.token)
    onDone()
  }
  return (
    <form onSubmit={submit}>
      <h2>Sign up</h2>
      <input value={email} onChange={e => setEmail(e.target.value)} placeholder="email" />
      <input type="password" value={password} onChange={e => setPassword(e.target.value)} placeholder="password" />
      <button>Sign up</button>
      <p>{msg}</p>
    </form>
  );
}

function Login({ onDone }: { onDone: () => void }) {
  const [email, setEmail] = useState("")
  const [password, setPassword] = useState("")
  const [msg, setMsg] = useState("")
  async function submit(e: React.FormEvent) {
    e.preventDefault()
    const r = await fetch(`${API}/api/login`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, password }) })
    if (!r.ok) { setMsg("Login failed"); return; }
    const d = await r.json()
    sessionStorage.setItem("token", d.token)
    onDone()
  }
  return (
    <form onSubmit={submit}>
      <h2>Log in</h2>
      <input value={email} onChange={e => setEmail(e.target.value)} placeholder="email" />
      <input type="password" value={password} onChange={e => setPassword(e.target.value)} placeholder="password" />
      <button>Log in</button>
      <p>{msg}</p>
    </form>
  );
}

type Profile = { address?: string | null; lat?: number | null; lng?: number | null; city?: string | null; diet?: string | null; allergens?: string[] | null; default_budget?: number | null };

function ProfilePage() {
  const [p, setP] = useState<Profile>({})
  const [msg, setMsg] = useState("")
  useEffect(() => {
    fetch(`${API}/api/profile`, { headers: authHeaders() })
      .then(r => r.json()).then(setP).catch(() => setMsg("Load failed"));
  }, []);
  async function save(e: React.FormEvent) {
    e.preventDefault();
    const r = await fetch(`${API}/api/profile`, { method: "PUT", headers: { "Content-Type": "application/json", ...authHeaders() }, body: JSON.stringify(p) });
    if (!r.ok) { setMsg("Save failed"); return; }
    const d = await r.json();
    setP(d);
    setMsg("Saved");
  }
  function set<K extends keyof Profile>(k: K, v: Profile[K]) {
    setP(prev => ({ ...prev, [k]: v }));
  }
  return (
    <form onSubmit={save}>
      <h2>Profile</h2>
      <input value={p.city ?? ""} onChange={e => set("city", e.target.value)} placeholder="city: Mumbai, Delhi, Pune, Bengaluru, Chennai, Hyderabad" />
      <input value={p.address ?? ""} onChange={e => set("address", e.target.value)} placeholder="address" />
      <input type="number" value={p.lat ?? ""} onChange={e => set("lat", e.target.value ? Number(e.target.value) : null)} placeholder="lat" />
      <input type="number" value={p.lng ?? ""} onChange={e => set("lng", e.target.value ? Number(e.target.value) : null)} placeholder="lng" />
      <input value={p.diet ?? ""} onChange={e => set("diet", e.target.value)} placeholder="diet" />
      <input value={(p.allergens ?? []).join(",")} onChange={e => set("allergens", e.target.value.split(",").map(s => s.trim()).filter(Boolean))} placeholder="allergens" />
      <input type="number" value={p.default_budget ?? ""} onChange={e => set("default_budget", e.target.value ? Number(e.target.value) : null)} placeholder="default budget" />
      <button>Save</button>
      <p>{msg}</p>
    </form>
  );
}

type CartItem = { dish_id: string; name: string; price: number; quantity: number }
type Cart = { restaurant_id: string | null; items: CartItem[]; total: number; eta_minutes: number | null }

function CartPanel({ cart }: { cart: Cart }) {
  return (
    <div className="panel">
      <h3>Cart</h3>
      {cart.restaurant_id ? <p>Restaurant: {cart.restaurant_id}</p> : <p>Empty cart</p>}
      <ul>
        {cart.items.map(i => <li key={i.dish_id}>{i.quantity}× {i.name} &nbsp;₹{i.price}</li>)}
      </ul>
      <p className="total">Total: ₹{cart.total}</p>
      {cart.eta_minutes != null && <p>ETA: about {cart.eta_minutes} min</p>}
    </div>
  );
}

function PreviewPanel({ preview, onConfirm, onDismiss }: { preview: any; onConfirm: () => void; onDismiss: () => void }) {
  return (
    <div className="panel preview">
      <h3>Order preview</h3>
      <ul>{preview.items.map((i: any, idx: number) => <li key={idx}>{i.quantity}× {i.dish_id}</li>)}</ul>
      <p>Total: ₹{preview.total}</p>
      {preview.eta_minutes != null && <p>ETA: about {preview.eta_minutes} min</p>}
      {preview.warning && <p className="warn">{preview.warning}</p>}
      <button onClick={onConfirm}>{preview.needs_second_confirmation ? "Confirm again" : "Confirm order"}</button>
      <button type="button" onClick={onDismiss}>Dismiss</button>
    </div>
  );
}

function OrderPanel({ order }: { order: any }) {
  return (
    <div className="panel">
      <h3>Order status</h3>
      <p><strong>#{order.id}</strong> {order.status}</p>
      <ul>
        {order.events.map((e: any, idx: number) => <li key={idx}>{e.created_at} {e.status}</li>)}
      </ul>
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

  return (
    <div className="shell">
      <main>
        <div className="panels">
          <div className="messages">
            {messages.map((m, i) => (
              <div key={i} className={"msg " + m.role}>
                <div className="bubble">{m.content}</div>
              </div>
            ))}
            {streaming && <div className="msg assistant"><div className="bubble"><span className="cursor">▋</span></div></div>}
            <div ref={endRef} />
          </div>
          <div className="sidebar">
            {cart && <CartPanel cart={cart} />}
            {preview && <PreviewPanel preview={preview} onConfirm={confirmOrder} onDismiss={() => setPreview(null)} />}
            {order && <OrderPanel order={order} />}
            <div className="panel trace">
              <h3>Tool calls</h3>
              {trace.map(t => (
                <details key={t.id}>
                  <summary>{t.name}</summary>
                  <pre>{JSON.stringify(t.args, null, 2)}</pre>
                  {t.result !== null && <pre>{t.result}</pre>}
                </details>
              ))}
            </div>
          </div>
        </div>
        <form onSubmit={submit}>
          <input value={input} onChange={e => setInput(e.target.value)} placeholder="Type your order…" disabled={streaming} />
          <button disabled={streaming || !input.trim()}>Send</button>
          {error && <p className="err">{error}</p>}
          <p className="hint">Say “yes”, “confirm”, “haan” or “haan kar do” to confirm a pending preview. Above ₹2000 you must confirm twice.</p>
        </form>
      </main>
    </div>
  )
}

export default function App() {
  const [page, setPage] = useState(sessionStorage.getItem("token") ? "chat" : "login")
  if (page === "signup") return <div><Signup onDone={() => setPage("profile")} /><button onClick={() => setPage("login")}>I already have an account</button></div>
  if (page === "login") return <div><Login onDone={() => setPage("chat")} /><button onClick={() => setPage("signup")}>Create an account</button></div>
  return (
    <div className="app">
      <nav>
        <button onClick={() => setPage("profile")}>Profile</button>
        <button onClick={() => setPage("chat")}>Chat</button>
        <button onClick={() => { sessionStorage.removeItem("token"); setPage("login") }}>Logout</button>
      </nav>
      {page === "profile" ? <ProfilePage /> : <Chat />}
    </div>
  );
}
