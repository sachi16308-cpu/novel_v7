import { createSupportRequest, deactivateMyAccount, deleteMyAccount, getChatMessages, getMyPreferences, getMyReadingStats, getMySupportRequests, sendChatMessage, updateMyPreferences } from "../api";
import { useCallback, useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";
import { showToast } from "../components/ToastViewport";
import { isGuestUser } from "../utils/guest";
import "./AccountPage.css";
import "./ContactLegal.css";
import "./ContactSupport.css";

/** Same FAQ content as Flutter HelpCenterScreen */
const FAQ = {
  "Account & Login": [
    {
      q: "How do I sign in with Google?",
      a: "On the login screen choose Continue with Google, pick your account, and complete the one-time profile form if this is your first visit. Later logins skip the form.",
    },
    {
      q: "Why am I asked to complete my profile?",
      a: "Only the first time you sign in with Google or email. We store display name and preferences so we do not ask again on that account.",
    },
    {
      q: "How do I sign out?",
      a: "Open Account (More) → Change accounts → Sign out. Reading progress stays linked to your account.",
    },
    {
      q: "Can I delete my account?",
      a: "Open Account → Profile management. You can deactivate your account temporarily or schedule permanent deletion with a 30-day cancellation period. You will be asked for your password to confirm.",
    },
  ],
  Reading: [
    {
      q: "How does reading progress work?",
      a: "Progress is saved per chapter as you read and when you track a story in Library. Resume continues where you left off on web and mobile.",
    },
    {
      q: "How are reading stats calculated?",
      a: "Your reading stats are calculated from the chapters and stories you read.",
    },
  ],
  "Writing & Stories": [
    {
      q: "How do I publish a story?",
      a: "Open Write, create a story, add chapters, and publish when you are ready.",
    },
    {
      q: "Where do likes and reviews appear?",
      a: "Your actions show under Profile. Interactions on your stories appear in notifications when enabled.",
    },
  ],
  "Notifications & Privacy": [
    {
      q: "What is Activity?",
      a: "Activity lists likes, comments, reviews, saves and follows related to your account when available from the API.",
    },
    {
      q: "How do I manage notification settings?",
      a: "Account → Settings → Notifications. Toggle reading reminders, new releases, recommendations and system messages (stored locally on web).",
    },
    {
      q: "Who can see my profile?",
      a: "Public profile shows display name, bio, and published stories. Email is only visible to you when signed in.",
    },
  ],
};

const GENRES = [
  "Romance",
  "Fantasy",
  "Thriller",
  "Mystery",
  "Sci-Fi",
  "Young Adult",
  "Horror",
  "LGBTQ+",
  "Werewolves",
  "Adventure",
  "Drama",
  "Humor",
];

const WARNINGS = ["Violence", "Strong language", "Sexual content", "Gore", "Abuse", "Suicide themes"];

function PageShell({ title, children }) {
  return (
    <div className="container page faq-page">
      <Link to="/account" className="page-back">
        ← Back to Account
      </Link>
      <h1>{title}</h1>
      {children}
    </div>
  );
}

export function AccountHelp() {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState({});

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return FAQ;
    const out = {};
    Object.entries(FAQ).forEach(([cat, items]) => {
      const match = items.filter(
        (it) => it.q.toLowerCase().includes(q) || it.a.toLowerCase().includes(q)
      );
      if (match.length) out[cat] = match;
    });
    return out;
  }, [query]);

  function toggle(key) {
    setOpen((prev) => ({ ...prev, [key]: !prev[key] }));
  }

  return (
    <PageShell title="Help Center">
      <input
        className="faq-search"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder="Search help topics…"
        aria-label="Search help"
      />
      {Object.keys(filtered).length === 0 ? (
        <p className="meta">No results. Try another keyword.</p>
      ) : (
        Object.entries(filtered).map(([cat, items]) => (
          <div key={cat} className="faq-cat">
            <h2 className="faq-cat-title">{cat}</h2>
            {items.map((it) => {
              const key = `${cat}:${it.q}`;
              const isOpen = !!open[key];
              return (
                <div key={key} className={`faq-item ${isOpen ? "open" : ""}`}>
                  <button type="button" className="faq-q" onClick={() => toggle(key)}>
                    <span>{it.q}</span>
                    <span>{isOpen ? "−" : "+"}</span>
                  </button>
                  <div className="faq-a">{it.a}</div>
                </div>
              );
            })}
          </div>
        ))
      )}
    </PageShell>
  );
}

const CONTACT_TOPICS = [
  "General Question",
  "Technical Problem",
  "Account & Login",
  "Story / Chapter Issue",
  "Writing & Publishing",
  "Report a Story",
  "Report a User",
  "Copyright / Content Issue",
  "Payment / Subscription",
  "Feedback & Suggestions",
  "Partnership / Business",
  "Other",
];

function contactStatusMeta(status) {
  const value = String(status || "open").toLowerCase();
  if (["progress", "in_progress", "in progress"].includes(value)) return { label: "In Progress", tone: "progress" };
  if (value === "resolved") return { label: "Resolved", tone: "resolved" };
  if (value === "closed") return { label: "Closed", tone: "closed" };
  return { label: "Open", tone: "open" };
}

function ContactTopicIcon({ topic }) {
  const paths = {
    "General Question": "M12 17v.01M12 14a2.5 2.5 0 0 0-1-4.8A3 3 0 1 1 15 6",
    "Technical Problem": "M8 8l8 8M6 16l-2 2 2 2 2-2M16 6l2-2 2 2-2 2",
    "Account & Login": "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM5 21a7 7 0 0 1 14 0",
    "Story / Chapter Issue": "M5 5h9a3 3 0 0 1 3 3v11H8a3 3 0 0 1-3-3V5ZM8 5v11",
    "Writing & Publishing": "M4 20l4-1 10-10-3-3L5 16l-1 4ZM13 7l3 3",
    "Report a Story": "M5 21V4M5 4h9l-1 3h6l-2 4 2 4H5",
    "Report a User": "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM5 21a7 7 0 0 1 14 0M18 3l3 3M21 3l-3 3",
    "Copyright / Content Issue": "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM9 9a4 4 0 1 0 0 6",
    "Payment / Subscription": "M3 7h18v10H3V7ZM3 11h18M7 15h3",
    "Feedback & Suggestions": "M12 3l2.4 5.4 5.9.6-4.4 3.9 1.3 5.8L12 15.8 6.8 18.7l1.3-5.8L3.7 9l5.9-.6L12 3Z",
    "Partnership / Business": "M8 12l-4 4 2 2 4-4M16 12l4 4-2 2-4-4M9 9l3-3 3 3M12 6v12",
    Other: "M12 6v6M12 17v.01M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z",
  };
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d={paths[topic] || paths["General Question"]} />
    </svg>
  );
}

function formatContactDate(value) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function AccountContact({ user }) {
  const signedIn = Boolean(user && !isGuestUser(user));
  const accountName = user?.display_name || user?.username || user?.name || "";
  const accountEmail = user?.email || "";
  const [tab, setTab] = useState("contact");
  const [guestName, setGuestName] = useState("");
  const [guestEmail, setGuestEmail] = useState("");
  const [topic, setTopic] = useState("");
  const [otherReason, setOtherReason] = useState("");
  const [message, setMessage] = useState("");
  const [loading, setLoading] = useState(false);
  const [ticket, setTicket] = useState("");
  const [error, setError] = useState("");
  const [requests, setRequests] = useState([]);
  const [requestsLoading, setRequestsLoading] = useState(false);
  const [requestsError, setRequestsError] = useState("");
  const [activeTicket, setActiveTicket] = useState(null);
  const [chatItems, setChatItems] = useState([]);
  const [chatLoading, setChatLoading] = useState(false);
  const [chatError, setChatError] = useState("");
  const [chatDraft, setChatDraft] = useState("");
  const [chatBusy, setChatBusy] = useState(false);

  const loadRequests = useCallback(async () => {
    if (!signedIn) return;
    setRequestsLoading(true);
    setRequestsError("");
    try {
      const response = await getMySupportRequests();
      setRequests(response?.items || []);
    } catch (err) {
      setRequestsError(String(err.message || "Contact request history could not load."));
    } finally {
      setRequestsLoading(false);
    }
  }, [signedIn]);

  const loadChat = useCallback(async () => {
    if (!signedIn) return;
    setChatLoading(true);
    setChatError("");
    try {
      const response = await getChatMessages();
      setChatItems(response?.items || []);
    } catch (err) {
      setChatError(String(err.message || "Live chat could not load."));
    } finally {
      setChatLoading(false);
    }
  }, [signedIn]);

  useEffect(() => {
    if (signedIn) void loadRequests();
  }, [signedIn, loadRequests]);

  useEffect(() => {
    if (!activeTicket) return undefined;
    const onKeyDown = (event) => {
      if (event.key === "Escape") setActiveTicket(null);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [activeTicket]);

  function openTab(nextTab) {
    setTab(nextTab);
    setError("");
    if (nextTab === "requests") void loadRequests();
    if (nextTab === "chat") void loadChat();
  }

  async function sendChat(e) {
    e.preventDefault();
    const text = chatDraft.trim();
    if (!text || chatBusy) return;
    setChatBusy(true);
    setChatError("");
    try {
      await sendChatMessage(text);
      setChatDraft("");
      const response = await getChatMessages();
      setChatItems(response?.items || []);
    } catch (err) {
      setChatError(String(err.message || "Message could not be sent."));
    } finally {
      setChatBusy(false);
    }
  }

  async function submit(e) {
    e.preventDefault();
    setError("");
    if (!topic) {
      setError("Please choose a topic.");
      return;
    }
    if (topic === "Other" && !otherReason.trim()) {
      setError("Please specify your reason.");
      return;
    }
    if (!message.trim()) {
      setError("Your message can't be empty.");
      return;
    }
    const email = (signedIn ? accountEmail : guestEmail).trim();
    const firstName = (signedIn ? accountName : guestName).trim() || "Reader";
    if (!email) {
      setError("Please enter your email address.");
      return;
    }
    setLoading(true);
    try {
      const displayTopic = topic === "Other" ? `Other: ${otherReason.trim()}` : topic;
      const response = await createSupportRequest({
        email,
        first_name: firstName,
        issue: displayTopic,
        subject: displayTopic,
        description: message.trim(),
        device_type: "web",
      });
      const id = response?.id ?? response?.ticket_id ?? response?.request_id;
      const nextTicket = id != null ? `#CNT-${id}` : `#CNT-${Date.now() % 100000}`;
      setTicket(nextTicket);
      setTopic("");
      setOtherReason("");
      setMessage("");
      showToast(`Message sent · Ticket ${nextTicket}`);
      if (signedIn) void loadRequests();
    } catch (err) {
      setError(String(err.message || "Could not send your message. Please try again."));
    } finally {
      setLoading(false);
    }
  }

  const openRequests = requests.filter((item) => !["resolved", "closed"].includes(String(item.status || "").toLowerCase())).length;
  const resolvedRequests = requests.filter((item) => String(item.status || "").toLowerCase() === "resolved").length;

  return (
    <div className="container page account-contact-page">
      <Link to="/account" className="page-back">← Back to Account</Link>
      <header className="contact-hero">
        <span className="contact-hero-glow" aria-hidden="true" />
        <div className="contact-hero-copy">
          <span className="eyebrow">WINGSAGA SUPPORT</span>
          <h1>We read every message.</h1>
          <p>Questions, bugs, story issues, or ideas for what we build next — send it to the team that actually reads it.</p>
          <div className="contact-hero-chips">
            <span><i aria-hidden="true" /> Replies in 1–2 business days</span>
            <a href="mailto:Wingsaga77@gmail.com">Wingsaga77@gmail.com</a>
          </div>
        </div>
        <div className="contact-hero-desk" aria-hidden="true">
          <span className="contact-hero-desk-kicker">SUPPORT DESK</span>
          <strong>12</strong>
          <span>topics handled by real people</span>
          <div className="contact-hero-desk-lines">
            <i /><i /><i />
          </div>
        </div>
      </header>

      <div className="contact-tabs" role="tablist" aria-label="Contact sections">
        <button type="button" role="tab" aria-selected={tab === "contact"} className={tab === "contact" ? "is-active" : ""} onClick={() => openTab("contact")}>
          <span className="contact-tab-icon" aria-hidden="true">✉</span> Contact us
        </button>
        <button type="button" role="tab" aria-selected={tab === "requests"} className={tab === "requests" ? "is-active" : ""} onClick={() => openTab("requests")}>
          <span className="contact-tab-icon" aria-hidden="true">▤</span> My requests
          {signedIn && requests.length ? <span className="contact-tab-count">{requests.length}</span> : null}
        </button>
        <button type="button" role="tab" aria-selected={tab === "chat"} className={tab === "chat" ? "is-active" : ""} onClick={() => openTab("chat")}>
          <span className="contact-tab-icon" aria-hidden="true">▰</span> Live chat
        </button>
      </div>

      {tab === "contact" ? (
        <div className="contact-grid">
          <section className="card-panel contact-form-card" aria-labelledby="contact-form-title">
            <div className="contact-form-head">
              <div>
                <span className="eyebrow">NEW TICKET</span>
                <h2 id="contact-form-title">Tell us what happened</h2>
              </div>
              <span className="contact-form-stamp">Private · goes to our team</span>
            </div>

            {ticket ? (
              <div className="contact-success" role="status">
                <span className="contact-success-icon" aria-hidden="true">✓</span>
                <div>
                  <strong>Your message has been sent</strong>
                  <p>Thank you. Our team will review it and reply if needed.</p>
                  <span className="contact-success-ticket">Ticket ID: {ticket}</span>
                </div>
                <div className="contact-success-actions">
                  {signedIn ? <button type="button" className="btn btn-primary btn-sm" onClick={() => openTab("requests")}>View my requests</button> : null}
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => setTicket("")}>Send another</button>
                </div>
              </div>
            ) : null}

            {error ? <div className="error-banner" role="alert">{error}</div> : null}

            <form className="contact-form" onSubmit={submit}>
              {signedIn ? (
                <div className="contact-identity">
                  <span className="contact-identity-avatar" aria-hidden="true">{(accountName || "R").slice(0, 1).toUpperCase()}</span>
                  <div className="contact-identity-copy">
                    <strong>{accountName || "Reader"}</strong>
                    <span>{accountEmail || "No email on file"}</span>
                  </div>
                  <span className="contact-identity-badge">Signed in</span>
                </div>
              ) : (
                <div className="contact-account-grid">
                  <label>
                    Your name
                    <input value={guestName} onChange={(e) => setGuestName(e.target.value)} placeholder="How should we address you?" autoComplete="name" />
                  </label>
                  <label>
                    Email address
                    <input type="email" value={guestEmail} onChange={(e) => setGuestEmail(e.target.value)} placeholder="you@example.com" autoComplete="email" required />
                  </label>
                </div>
              )}

              <fieldset className="contact-topic-fieldset">
                <legend>What can we help you with?</legend>
                <p className="contact-field-hint">Pick the closest topic — it routes your message to the right person.</p>
                <div className="contact-topic-grid" role="radiogroup" aria-label="Contact topic">
                  {CONTACT_TOPICS.map((item) => (
                    <label key={item} className={`contact-topic${topic === item ? " is-selected" : ""}`}>
                      <input type="radio" name="contact-topic" value={item} checked={topic === item} onChange={() => setTopic(item)} />
                      <span className="contact-topic-icon"><ContactTopicIcon topic={item} /></span>
                      <span className="contact-topic-label">{item}</span>
                    </label>
                  ))}
                </div>
              </fieldset>

              {topic === "Other" ? (
                <label className="contact-other-field">
                  Please specify your reason
                  <input value={otherReason} onChange={(e) => setOtherReason(e.target.value)} placeholder="Tell us what you would like to contact us about…" required />
                </label>
              ) : null}

              <div className="contact-message-field">
                <div className="contact-message-head">
                  <label htmlFor="contact-message">Your message</label>
                  <span className={message.length > 900 ? "is-near-limit" : ""}>{message.length}/1000</span>
                </div>
                <textarea
                  id="contact-message"
                  value={message}
                  onChange={(e) => setMessage(e.target.value)}
                  maxLength={1000}
                  rows={6}
                  placeholder="Tell us how we can help you…"
                  required
                />
                <p className="contact-field-hint">Include story names, chapter numbers, or error messages so we can help faster.</p>
              </div>

              <div className="contact-form-foot">
                <button type="submit" className="btn btn-primary contact-submit" disabled={loading}>
                  {loading ? <><span className="contact-spinner" aria-hidden="true" /> Sending…</> : "Send message"}
                </button>
                <p>We never ask for your password. Read our <Link to="/account/privacy">privacy policy</Link>.</p>
              </div>
            </form>
          </section>

          <aside className="contact-side">
            <section className="card-panel contact-side-card contact-process-card">
              <span className="eyebrow">WHAT HAPPENS NEXT</span>
              <h2>From send to solved</h2>
              <ol className="contact-steps">
                <li>
                  <span>01</span>
                  <div><strong>You send a ticket</strong><p>You get a ticket ID instantly — keep it for reference.</p></div>
                </li>
                <li>
                  <span>02</span>
                  <div><strong>We review it</strong><p>Our team reads every message and routes it to the right person.</p></div>
                </li>
                <li>
                  <span>03</span>
                  <div><strong>You get a reply</strong><p>Track the status and admin reply under <strong>My requests</strong>.</p></div>
                </li>
              </ol>
            </section>
            <section className="card-panel contact-side-card">
              <span className="eyebrow">BEFORE YOU WRITE</span>
              <h2>A faster answer</h2>
              <ul className="contact-tips">
                <li>Include story names, chapter numbers, and any error messages.</li>
                <li>For account issues, use the email address linked to your account.</li>
                <li>Never include your password in a support request.</li>
              </ul>
              <Link className="contact-side-link" to="/account/help">Browse the help center →</Link>
            </section>
            <section className="card-panel contact-side-card contact-side-card--quiet">
              <span className="eyebrow">NEED US DIRECTLY?</span>
              <h2>Email the team</h2>
              <p>Prefer email? Write to us and we will reply within 1–2 business days.</p>
              <a className="contact-side-link" href="mailto:Wingsaga77@gmail.com">Wingsaga77@gmail.com</a>
            </section>
          </aside>
        </div>
      ) : null}

      {tab === "requests" ? (
        <section className="card-panel contact-requests" aria-labelledby="contact-requests-title">
          <div className="contact-section-head">
            <div>
              <span className="eyebrow">YOUR CONVERSATIONS</span>
              <h2 id="contact-requests-title">My requests</h2>
            </div>
            {signedIn ? <button type="button" className="btn btn-ghost btn-sm" onClick={() => loadRequests()} disabled={requestsLoading}>Refresh</button> : null}
          </div>

          {signedIn && requests.length ? (
            <div className="contact-request-summary">
              <div><strong>{requests.length}</strong><span>Total tickets</span></div>
              <div><strong>{openRequests}</strong><span>Open</span></div>
              <div><strong>{resolvedRequests}</strong><span>Resolved</span></div>
            </div>
          ) : null}

          {!signedIn ? (
            <div className="contact-empty">
              <span className="contact-empty-icon" aria-hidden="true">→</span>
              <h3>Sign in to see your requests</h3>
              <p>Your tickets and support replies are linked to your Wingsaga account.</p>
              <Link className="btn btn-primary" to="/login">Sign in</Link>
            </div>
          ) : requestsLoading && !requests.length ? (
            <div className="contact-empty" role="status">
              <span className="contact-spinner contact-spinner--large" aria-hidden="true" />
              <p>Loading your contact requests…</p>
            </div>
          ) : requestsError && !requests.length ? (
            <div className="contact-empty" role="alert">
              <span className="contact-empty-icon" aria-hidden="true">⚠</span>
              <h3>Contact request history could not load.</h3>
              <p>{requestsError}</p>
              <button type="button" className="btn btn-ghost" onClick={() => loadRequests()}>Try again</button>
            </div>
          ) : !requests.length ? (
            <div className="contact-empty">
              <span className="contact-empty-icon" aria-hidden="true">✉</span>
              <h3>No contact requests yet</h3>
              <p>When you send us a message, it will appear here with any reply.</p>
              <button type="button" className="btn btn-primary" onClick={() => openTab("contact")}>Send a message</button>
            </div>
          ) : (
            <div className="contact-request-list">
              {requests.map((item) => {
                const meta = contactStatusMeta(item.status);
                const reply = String(item.admin_reply || "").trim();
                return (
                  <button
                    type="button"
                    className="contact-request-card"
                    key={item.id}
                    onClick={() => setActiveTicket(item)}
                    aria-label={`Open request ${item.ticket_id || item.id}`}
                  >
                    <span className="contact-request-top">
                      <strong>{item.topic || item.subject || "Contact request"}</strong>
                      <span className={`contact-status is-${meta.tone}`}>{meta.label}</span>
                    </span>
                    <span className="contact-request-id">{item.ticket_id || `#CNT-${item.id}`}</span>
                    <span className="contact-request-date">Sent {formatContactDate(item.created_at)}</span>
                    <span className={`contact-request-reply ${reply ? "has-reply" : ""}`}>
                      {reply ? "View support reply →" : "Awaiting a reply"}
                    </span>
                  </button>
                );
              })}
            </div>
          )}
        </section>
      ) : null}

      {tab === "chat" ? (
        <section className="card-panel contact-chat" aria-labelledby="contact-chat-title">
          <div className="contact-section-head">
            <div>
              <span className="eyebrow">LIVE CHAT</span>
              <h2 id="contact-chat-title">Message Wingsaga support</h2>
            </div>
            {signedIn ? <button type="button" className="btn btn-ghost btn-sm" onClick={() => loadChat()} disabled={chatLoading}>Refresh</button> : null}
          </div>
          {!signedIn ? (
            <div className="contact-empty">
              <span className="contact-empty-icon" aria-hidden="true">→</span>
              <h3>Sign in to start a live chat</h3>
              <p>Live chat messages go to the admin team and replies appear here.</p>
              <Link className="btn btn-primary" to="/login">Sign in</Link>
            </div>
          ) : (
            <>
              <p className="contact-chat-note">Messages are delivered to the admin team. Replies appear here.</p>
              <div className="account-chat-messages contact-chat-messages" aria-live="polite">
                {chatLoading && !chatItems.length ? <p className="meta">Loading messages…</p> : null}
                {chatError && !chatItems.length ? <p className="contact-chat-error" role="alert">{chatError}</p> : null}
                {!chatLoading && !chatItems.length && !chatError ? <p className="meta">No messages yet. Say hello — support will reply here.</p> : null}
                {chatItems.map((item) => {
                  const isAdmin = String(item.sender || "user").toLowerCase() === "admin";
                  return (
                    <article className={`account-chat-message ${isAdmin ? "is-admin" : "is-user"}`} key={item.id}>
                      <span>{item.message}</span>
                      <small>{isAdmin ? "Wingsaga support" : "You"}</small>
                    </article>
                  );
                })}
              </div>
              {chatError && chatItems.length ? <p className="contact-chat-error" role="alert">{chatError}</p> : null}
              <form className="account-chat-compose contact-chat-compose" onSubmit={sendChat}>
                <input value={chatDraft} onChange={(event) => setChatDraft(event.target.value)} maxLength={4000} placeholder="Type a message…" aria-label="Message Wingsaga support" />
                <button className="btn btn-primary" disabled={chatBusy || !chatDraft.trim()}>{chatBusy ? "Sending…" : "Send"}</button>
              </form>
            </>
          )}
        </section>
      ) : null}

      {activeTicket ? createPortal(
        <div className="account-action-overlay" role="presentation" onClick={() => setActiveTicket(null)}>
          <div className="contact-ticket-dialog" role="dialog" aria-modal="true" aria-labelledby="contact-ticket-title" onClick={(event) => event.stopPropagation()}>
            <span className="contact-ticket-kicker">{activeTicket.ticket_id || `#CNT-${activeTicket.id}`}</span>
            <h3 id="contact-ticket-title">{activeTicket.topic || activeTicket.subject || "Contact request"}</h3>
            <div className="contact-ticket-meta">
              <span className={`contact-status is-${contactStatusMeta(activeTicket.status).tone}`}>{contactStatusMeta(activeTicket.status).label}</span>
              <span>Sent {formatContactDate(activeTicket.created_at)}</span>
            </div>
            <div className="contact-ticket-body">
              <span>Your message</span>
              <p>{activeTicket.message || activeTicket.description || "—"}</p>
            </div>
            {String(activeTicket.admin_reply || "").trim() ? (
              <div className="contact-ticket-reply">
                <span>Support reply</span>
                <p>{activeTicket.admin_reply}</p>
              </div>
            ) : (
              <p className="contact-ticket-pending">Our team has not replied yet. You will see the reply here.</p>
            )}
            <button type="button" className="btn btn-ghost" onClick={() => setActiveTicket(null)}>Close</button>
          </div>
        </div>,
        document.body,
      ) : null}
    </div>
  );
}

export function AccountStats({ user }) {
  const guest = isGuestUser(user);
  const [stats, setStats] = useState(null);
  const [loading, setLoading] = useState(!guest);
  const [error, setError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    if (guest) {
      setLoading(false);
      return undefined;
    }
    let cancelled = false;
    setLoading(true);
    setError("");
    getMyReadingStats()
      .then((data) => { if (!cancelled) setStats(data || {}); })
      .catch((err) => { if (!cancelled) setError(err.message || "Reading stats could not load."); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [guest, user?.id, user?.user_id, reloadKey]);

  if (guest) {
    return (
      <PageShell title="Reading stats">
        <section className="guest-lock card-panel">
          <h2>Your reading journey</h2>
          <p className="meta">Sign in to sync reading totals and genre activity across devices.</p>
          <Link className="btn btn-primary" to="/login">Sign in</Link>
        </section>
      </PageShell>
    );
  }

  return (
    <PageShell title="Reading stats">
      {error ? <div className="error-banner" role="alert">{error} <button type="button" className="btn btn-ghost btn-sm" onClick={() => setReloadKey((key) => key + 1)}>Retry</button></div> : null}
      <div className="profile-stat-row">
        <div className="profile-stat-card">
          <strong>{loading ? "—" : Number(stats?.books_read || 0).toLocaleString()}</strong>
          <span>Books read</span>
        </div>
        <div className="profile-stat-card">
          <strong>{loading ? "—" : Number(stats?.pages_read || 0).toLocaleString()}</strong>
          <span>Pages read</span>
        </div>
        <div className="profile-stat-card">
          <strong>{loading ? "—" : Number(stats?.current_streak || 0).toLocaleString()}</strong>
          <span>Current streak</span>
        </div>
        <div className="profile-stat-card">
          <strong>{loading ? "—" : Number(stats?.month_books || 0).toLocaleString()}</strong>
          <span>This month</span>
        </div>
      </div>
      <section className="reading-stats-genres">
        <h2>Top genres</h2>
        {stats?.top_genres?.length ? <div className="reading-genre-list">{stats.top_genres.map((genre) => <div className="reading-genre-row" key={genre.name}><span>{genre.name}</span><strong>{genre.count}</strong></div>)}</div> : <p className="meta">Genre activity will appear as you add stories to your library.</p>}
      </section>
      <Link className="btn btn-primary" to="/library">Open library</Link>
    </PageShell>
  );
}

export function AccountNotifications() {
  const [flags, setFlags] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem("nh_notif") || "{}");
    } catch {
      return {};
    }
  });
  const [status, setStatus] = useState("");
  useEffect(() => { getMyPreferences().then((p) => { if (p?.notifications) setFlags(p.notifications); }).catch((e) => setStatus(e.message)); }, []);
  async function toggle(key) {
    const next = { ...flags, [key]: !flags[key] };
    setFlags(next); setStatus("Saving…");
    try { await updateMyPreferences({ notifications: { [key]: next[key] } }); localStorage.setItem("nh_notif", JSON.stringify(next)); setStatus("Saved to your account"); }
    catch (e) { setFlags(flags); setStatus(e.message || "Could not save preference"); }
  }
  const rows = [
    ["reading_reminders", "Reading reminders"],
    ["new_releases", "New releases"],
    ["recommendations", "Recommendations"],
    ["marketing", "Wingsaga updates"],
    ["system", "System messages"],
  ];
  return (
    <PageShell title="Notifications">
      <div className="account-section">
        {rows.map(([key, label]) => (
          <div key={key} className="toggle-row">
            <span>{label}</span>
            <button
              type="button"
              className={`toggle-switch ${flags[key] !== false ? "on" : ""}`}
              aria-pressed={flags[key] !== false}
              onClick={() => toggle(key)}
            />
          </div>
        ))}
      </div>
      <p className="meta" role="status">{status || "Preferences sync with your Wingsaga account."}</p>
    </PageShell>
  );
}

export function AccountGenres() {
  const [selected, setSelected] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem("nh_genres") || "[]");
    } catch {
      return [];
    }
  });
  const [status, setStatus] = useState("");
  useEffect(() => { getMyPreferences().then((p) => { if (Array.isArray(p?.favourite_genres)) setSelected(p.favourite_genres); }).catch((e) => setStatus(e.message)); }, []);
  async function toggle(g) {
    const next = selected.includes(g) ? selected.filter((x) => x !== g) : [...selected, g];
    setSelected(next); setStatus("Saving…");
    try { await updateMyPreferences({ favourite_genres: next }); localStorage.setItem("nh_genres", JSON.stringify(next)); setStatus("Saved to your account"); }
    catch (e) { setSelected(selected); setStatus(e.message || "Could not save genres"); }
  }
  return (
    <PageShell title="Favourite genres">
      <div className="account-section">
        <div className="chip-grid">
          {GENRES.map((g) => (
            <button
              key={g}
              type="button"
              className={`genre-chip ${selected.includes(g) ? "on" : ""}`}
              onClick={() => toggle(g)}
            >
              {g}
            </button>
          ))}
        </div>
      </div>
      <p className="meta" role="status">{status || "Selected genres personalize your account across devices."}</p>
    </PageShell>
  );
}

export function AccountWarnings() {
  const [selected, setSelected] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem("nh_warn") || "[]");
    } catch {
      return [];
    }
  });
  const [status, setStatus] = useState("");
  useEffect(() => { getMyPreferences().then((p) => { if (p?.content_warnings) setSelected(Object.keys(p.content_warnings).filter((k) => p.content_warnings[k])); }).catch((e) => setStatus(e.message)); }, []);
  async function toggle(w) {
    const next = selected.includes(w) ? selected.filter((x) => x !== w) : [...selected, w];
    setSelected(next); setStatus("Saving…");
    try { await updateMyPreferences({ content_warnings: Object.fromEntries(WARNINGS.map((item) => [item, next.includes(item)])) }); localStorage.setItem("nh_warn", JSON.stringify(next)); setStatus("Saved to your account"); }
    catch (e) { setSelected(selected); setStatus(e.message || "Could not save content warnings"); }
  }
  return (
    <PageShell title="Content warnings">
      <div className="account-section">
        <div className="chip-grid">
          {WARNINGS.map((w) => (
            <button
              key={w}
              type="button"
              className={`genre-chip ${selected.includes(w) ? "on" : ""}`}
              onClick={() => toggle(w)}
            >
              {w}
            </button>
          ))}
        </div>
      </div>
      <p className="meta" role="status">{status || "These choices sync with your Wingsaga account."}</p>
    </PageShell>
  );
}

const LEGAL_DOCS = {
  privacy: {
    eyebrow: "LEGAL · PRIVACY",
    title: "Privacy Policy",
    subtitle: "How Wingsaga collects, uses, shares, and protects the information you share with us.",
    highlights: [
      { icon: "⊘", title: "We never sell your data", text: "Wingsaga does not sell personal information as a business practice." },
      { icon: "◎", title: "You are in control", text: "Request access, correction, portability, or deletion at any time." },
      { icon: "16", title: "Built for ages 16+", text: "Stories marked 18+ stay behind clear age restrictions." },
      { icon: "✉", title: "Questions welcome", text: "Write to Wingsaga77@gmail.com and our team will help." },
    ],
  },
  terms: {
    eyebrow: "LEGAL · TERMS",
    title: "Terms of Service",
    subtitle: "The rules, rights, and responsibilities that keep Wingsaga a safe place to read and write.",
    highlights: [
      { icon: "✓", title: "Ages 16+", text: "You must meet the minimum age to create a Wingsaga account." },
      { icon: "©", title: "Your stories stay yours", text: "You keep ownership of the writing you publish." },
      { icon: "⚑", title: "Community first", text: "Moderation and reporting tools protect readers and writers." },
      { icon: "✉", title: "Questions welcome", text: "Write to Wingsaga77@gmail.com and our team will help." },
    ],
  },
};

function parseLegalDocument(raw) {
  const text = String(raw || "").replace(/\r/g, "");
  const lines = text.split("\n");
  let lastUpdated = "";
  let expected = 1;
  const intro = [];
  const sections = [];
  let current = null;

  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) continue;
    const updated = line.match(/^Last Updated:\s*(.+)$/i);
    if (updated) {
      lastUpdated = updated[1].trim();
      continue;
    }
    if (!sections.length && !current && /^wingsaga\s*[—–-]/i.test(line)) continue;
    const numbered = line.match(/^(\d+)\.\s+(.+)$/);
    if (numbered && Number(numbered[1]) === expected) {
      current = { id: `legal-${numbered[1]}`, number: numbered[1], title: numbered[2], blocks: [] };
      sections.push(current);
      expected += 1;
      continue;
    }
    if (!current) {
      intro.push(line);
      continue;
    }
    if (line.startsWith("- ")) {
      current.blocks.push({ type: "li", text: line.slice(2) });
      continue;
    }
    const subhead = line.match(/^(\d+\.\d+)\s+(.+)$/);
    if (subhead) {
      current.blocks.push({ type: "h3", number: subhead[1], text: subhead[2] });
      continue;
    }
    current.blocks.push({ type: "p", text: line });
  }

  const wordCount = text.split(/\s+/).filter(Boolean).length;
  return { lastUpdated, intro, sections, readMinutes: Math.max(3, Math.round(wordCount / 220)) };
}

const LEGAL_LINK_PATTERN = /(https?:\/\/[^\s]+|[\w.+-]+@[\w-]+\.[\w.-]+)/g;

function linkifyLegalText(value) {
  return String(value).split(LEGAL_LINK_PATTERN).map((part, index) => {
    if (!part) return null;
    if (/^https?:\/\//.test(part)) {
      return <a key={index} href={part} target="_blank" rel="noopener noreferrer">{part}</a>;
    }
    if (/^[\w.+-]+@[\w-]+\.[\w.-]+$/.test(part)) {
      return <a key={index} href={`mailto:${part}`}>{part}</a>;
    }
    return part;
  });
}

function LegalBlocks({ blocks }) {
  const output = [];
  let list = [];
  const flushList = () => {
    if (!list.length) return;
    output.push(
      <ul key={`legal-list-${output.length}`} className="legal-list">
        {list.map((item, index) => <li key={index}>{linkifyLegalText(item)}</li>)}
      </ul>
    );
    list = [];
  };

  blocks.forEach((block, index) => {
    if (block.type === "li") {
      list.push(block.text);
      return;
    }
    flushList();
    if (block.type === "h3") {
      output.push(
        <h3 key={`legal-h3-${index}`} className="legal-subheading">
          <span>{block.number}</span>{block.text}
        </h3>
      );
    } else {
      output.push(<p key={`legal-p-${index}`}>{linkifyLegalText(block.text)}</p>);
    }
  });
  flushList();
  return <>{output}</>;
}

const COOKIE_SECTIONS = [
  { t: "Essential cookies and local storage", b: "We store your login session, CSRF token and UI preferences (theme, notification toggles) so the site works and keeps you signed in." },
  { t: "Analytics", b: "With your consent we use privacy-friendly analytics to understand how readers use Wingsaga and to improve recommendations." },
  { t: "Advertising cookies", b: "We may display ads served by Google AdSense and its partners. Google uses cookies to serve ads based on your visits to this and other sites. You can opt out of personalised ads in Google Ads Settings or through the consent controls on the site." },
  { t: "Managing your choices", b: "You can change your consent choices at any time using the Privacy choices button in the footer, or manage cookies in your browser settings." },
];

export function AccountLegal({ kind }) {
  const isCookies = kind === "cookies";
  const meta = LEGAL_DOCS[kind] || LEGAL_DOCS.privacy;
  const sourceFile = kind === "terms" ? "/legal/terms.txt" : "/legal/privacy.txt";
  const [policyText, setPolicyText] = useState("");
  const [loadError, setLoadError] = useState("");
  const [activeSection, setActiveSection] = useState("");
  const [readProgress, setReadProgress] = useState(0);

  useEffect(() => {
    if (isCookies) return undefined;
    let active = true;
    const file = sourceFile;
    setPolicyText("");
    setLoadError("");
    fetch(file)
      .then((response) => {
        if (!response.ok) throw new Error("Could not load policy");
        return response.text();
      })
      .then((text) => { if (active) setPolicyText(text); })
      .catch(() => { if (active) setLoadError("This document could not be loaded. Please contact Wingsaga77@gmail.com."); });
    return () => { active = false; };
  }, [kind, isCookies, sourceFile]);

  const legalDoc = useMemo(() => parseLegalDocument(policyText), [policyText]);

  useEffect(() => {
    if (isCookies || !legalDoc.sections.length) return undefined;
    const nodes = legalDoc.sections
      .map((section) => document.getElementById(section.id))
      .filter(Boolean);
    if (!nodes.length || typeof IntersectionObserver === "undefined") return undefined;
    const observer = new IntersectionObserver((entries) => {
      const visible = entries
        .filter((entry) => entry.isIntersecting)
        .sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
      if (visible?.target?.id) setActiveSection(visible.target.id);
    }, { rootMargin: "-28% 0px -58% 0px", threshold: [0, 0.2, 0.6, 1] });
    nodes.forEach((node) => observer.observe(node));
    return () => observer.disconnect();
  }, [isCookies, legalDoc]);

  useEffect(() => {
    if (isCookies || !policyText) return undefined;
    const onScroll = () => {
      const doc = document.querySelector(".legal-doc");
      if (!doc) return;
      const rect = doc.getBoundingClientRect();
      const total = Math.max(rect.height - window.innerHeight + 120, 1);
      const travelled = Math.min(Math.max(-rect.top + 120, 0), total);
      setReadProgress(Math.round((travelled / total) * 100));
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
    return () => window.removeEventListener("scroll", onScroll);
  }, [isCookies, policyText]);

  if (isCookies) {
    return (
      <div className="container page legal-page legal-page--cookies">
        <Link to="/account" className="page-back">← Back to Account</Link>
        <header className="legal-hero">
          <span className="eyebrow">LEGAL · COOKIES</span>
          <h1>Cookie preferences</h1>
          <p>How this website uses local storage and cookies to keep your session working.</p>
        </header>
        <div className="legal-summary-grid">
          {COOKIE_SECTIONS.map((section) => (
            <article className="card-panel legal-summary-card" key={section.t}>
              <h2>{section.t}</h2>
              <p>{section.b}</p>
            </article>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="container page legal-page">
      <Link to="/account" className="page-back">← Back to Account</Link>

      <header className="legal-hero">
        <span className="legal-hero-orbit" aria-hidden="true" />
        <span className="eyebrow">{meta.eyebrow}</span>
        <h1>{meta.title}</h1>
        <p>{meta.subtitle}</p>
        <div className="legal-hero-meta">
          <span className="legal-meta-pill">Last updated <strong>{legalDoc.lastUpdated || "27 October 2026"}</strong></span>
          <span className="legal-meta-pill">{legalDoc.readMinutes} min read</span>
          <span className="legal-meta-pill">{legalDoc.sections.length || "—"} sections</span>
        </div>
        <div className="legal-hero-actions">
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => window.print()}>Print / save as PDF</button>
          <a className="btn btn-ghost btn-sm" href={sourceFile} download>Download text</a>
        </div>
      </header>

      <div className="legal-summary-grid">
        {meta.highlights.map((item) => (
          <article className="legal-summary-card" key={item.title}>
            <span className="legal-summary-icon" aria-hidden="true">{item.icon}</span>
            <h2>{item.title}</h2>
            <p>{item.text}</p>
          </article>
        ))}
      </div>

      {loadError ? <div className="error-banner" role="alert">{loadError}</div> : null}

      {!policyText && !loadError ? (
        <div className="legal-loading" role="status">
          <span className="contact-spinner contact-spinner--large" aria-hidden="true" />
          <p>Loading policy…</p>
        </div>
      ) : null}

      {policyText ? (
        <div className="legal-layout">
          <aside className="legal-toc" aria-label="On this page">
            <div className="legal-toc-sticky">
              <span className="eyebrow">ON THIS PAGE</span>
              <div className="legal-progress" role="progressbar" aria-label="Document reading progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow={readProgress}>
                <span style={{ width: `${readProgress}%` }} />
              </div>
              <nav>
                {legalDoc.sections.map((section) => (
                  <a
                    key={section.id}
                    href={`#${section.id}`}
                    className={activeSection === section.id ? "is-active" : undefined}
                    aria-current={activeSection === section.id ? "location" : undefined}
                  >
                    <span>{section.number}</span>{section.title}
                  </a>
                ))}
              </nav>
              <div className="legal-toc-help">
                <strong>Need help with this document?</strong>
                <p>Our team can answer questions about anything you read here.</p>
                <Link to="/account/contact" className="legal-toc-button">Contact us</Link>
                <a href="mailto:Wingsaga77@gmail.com">Wingsaga77@gmail.com</a>
              </div>
            </div>
          </aside>

          <article className="legal-doc">
            {legalDoc.intro.length ? (
              <section className="legal-section legal-section--intro">
                {legalDoc.intro.map((line, index) => <p key={index}>{linkifyLegalText(line)}</p>)}
              </section>
            ) : null}

            {legalDoc.sections.map((section) => (
              <section key={section.id} id={section.id} className="legal-section">
                <div className="legal-section-head">
                  <span className="legal-section-number">{section.number.padStart(2, "0")}</span>
                  <h2>{section.title}</h2>
                </div>
                <div className="legal-section-body">
                  <LegalBlocks blocks={section.blocks} />
                </div>
              </section>
            ))}

            <footer className="legal-footer-card">
              <div>
                <span className="eyebrow">STILL HAVE QUESTIONS?</span>
                <h2>We are happy to explain.</h2>
                <p>Send our team a message and we will walk you through how Wingsaga handles your information.</p>
              </div>
              <div className="legal-footer-actions">
                <Link to="/account/contact" className="btn btn-primary">Contact us</Link>
                <a href="mailto:Wingsaga77@gmail.com" className="btn btn-ghost">Email support</a>
                <button type="button" className="btn btn-ghost" onClick={() => window.scrollTo({ top: 0, behavior: "smooth" })}>Back to top</button>
              </div>
            </footer>
          </article>
        </div>
      ) : null}
    </div>
  );
}

const LANGUAGE_OPTIONS = [
  ["en", "English"],
  ["si", "Sinhala"],
  ["ta", "Tamil"],
  ["hi", "Hindi"],
  ["bn", "Bengali"],
  ["ur", "Urdu"],
  ["ne", "Nepali"],
  ["ml", "Malayalam"],
  ["te", "Telugu"],
  ["mr", "Marathi"],
  ["gu", "Gujarati"],
  ["ja", "Japanese"],
  ["zh", "Chinese"],
  ["fr", "French"],
  ["de", "German"],
  ["es", "Spanish"],
  ["ar", "Arabic"],
  ["ms", "Malay"],
  ["id", "Indonesian"],
  ["tl", "Filipino"],
];

const REGION_OPTIONS = [
  ["", "Auto-detect from my connection"],
  ["LK", "Sri Lanka"], ["IN", "India"], ["US", "United States"],
  ["GB", "United Kingdom"], ["AU", "Australia"], ["CA", "Canada"],
  ["PK", "Pakistan"], ["BD", "Bangladesh"], ["SG", "Singapore"],
  ["MY", "Malaysia"], ["PH", "Philippines"], ["NZ", "New Zealand"],
];

export function AccountLanguage() {
  const [language, setLanguage] = useState("en");
  const [region, setRegion] = useState("");
  const [status, setStatus] = useState("");
  useEffect(() => {
    getMyPreferences().then((p) => {
      const stored = String(p?.language || "en");
      setLanguage(LANGUAGE_OPTIONS.some(([code]) => code === stored) ? stored : "en");
      setRegion(p?.region || "");
    }).catch((e) => setStatus(e.message));
  }, []);
  async function save(patch) {
    setStatus("Saving…");
    try {
      await updateMyPreferences(patch);
      setStatus("Saved to your account");
    } catch (err) {
      setStatus(err.message || "Could not save preferences");
    }
  }
  return (
    <PageShell title="Language & region">
      <div className="account-section">
        <label className="toggle-row"><span>Story feed language</span><select value={language} onChange={(e) => { const value = e.target.value; setLanguage(value); save({ language: value }); }}>{LANGUAGE_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
        <label className="toggle-row"><span>Recommendation region</span><select value={region} onChange={(e) => { const value = e.target.value; setRegion(value); save({ region: value }); }}>{REGION_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
      </div>
      <p className="meta" role="status">{status || "Your feed language and region shape the books on your home page alongside your reading activity. Choose a language to see those stories mixed with English; English keeps your feed English-first. Choose Auto-detect to use your connection country."}</p>
    </PageShell>
  );
}

const ACCOUNT_ACTIONS = {
  deactivate: {
    title: "Deactivate your account?",
    body: "Enter your password to confirm. Your profile and stories will be preserved, and you will be signed out. Sign in again any time to reactivate your account.",
    confirmLabel: "Deactivate",
    success: "Your account is deactivated. You will be signed out; sign in again to reactivate it.",
    errorPrefix: "Could not deactivate account",
    run: deactivateMyAccount,
  },
  delete: {
    title: "Schedule account deletion?",
    body: "Enter your password to confirm. Your account and authored stories will be scheduled for permanent deletion. You will be signed out. Sign in within 30 days to cancel; after that, your account data will be permanently removed.",
    confirmLabel: "Delete account",
    success: "Account deletion is scheduled. You will be signed out. Sign in within 30 days to cancel deletion.",
    errorPrefix: "Could not schedule account deletion",
    run: deleteMyAccount,
  },
};

function ProfileManagement({ onLogout }) {
  const [action, setAction] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const config = action ? ACCOUNT_ACTIONS[action] : null;

  function open(nextAction) {
    setAction(nextAction);
    setPassword("");
    setError("");
  }

  function close() {
    if (busy) return;
    setAction("");
    setPassword("");
    setError("");
  }

  async function submit(event) {
    event.preventDefault();
    if (!config || busy) return;
    const value = password.trim();
    if (!value) {
      setError("Enter your password to continue.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await config.run(value);
      setAction("");
      setPassword("");
      showToast(config.success);
      await onLogout?.();
    } catch (err) {
      setError(`${config.errorPrefix}: ${err?.message || "Please try again."}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="account-danger card-panel" aria-labelledby="account-danger-title">
      <div className="account-danger-copy">
        <span className="eyebrow">PROFILE MANAGEMENT</span>
        <h2 id="account-danger-title">Deactivate or delete your account</h2>
        <p className="meta">
          Deactivating hides your account until you sign in again. Deleting schedules permanent removal with a
          30-day window to change your mind. Your profile and stories are never touched by support.
        </p>
      </div>
      <div className="account-danger-actions">
        <button type="button" className="btn btn-ghost" onClick={() => open("deactivate")}>
          Deactivate account
        </button>
        <button type="button" className="btn btn-danger" onClick={() => open("delete")}>
          Delete account
        </button>
      </div>

      {config ? createPortal(
        <div className="account-action-overlay" role="presentation" onClick={close}>
          <form
            className="account-action-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="account-action-title"
            onClick={(event) => event.stopPropagation()}
            onSubmit={submit}
          >
            <h3 id="account-action-title">{config.title}</h3>
            <p>{config.body}</p>
            <label>
              <span>Password</span>
              <input
                type="password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                autoComplete="current-password"
                autoFocus
                disabled={busy}
              />
            </label>
            <p className="account-action-hint">
              No password yet (for example, a Google-only account)? Set one in{" "}
              <Link to="/profile">Profile settings</Link> under “New password (optional)”, then come back here.
            </p>
            {error ? <p className="account-action-error" role="alert">{error}</p> : null}
            <div className="account-action-buttons">
              <button type="button" className="btn btn-ghost" onClick={close} disabled={busy}>Cancel</button>
              <button type="submit" className="btn btn-danger" disabled={busy}>
                {busy ? "Please wait…" : config.confirmLabel}
              </button>
            </div>
          </form>
        </div>,
        document.body,
      ) : null}
    </section>
  );
}

/** @deprecated name kept for App imports */
export function AccountSimple({ title, body }) {
  return (
    <PageShell title={title}>
      <div className="legal-block">
        <p>{body}</p>
      </div>
    </PageShell>
  );
}

const ACCOUNT_MENU_ICONS = {
  "/library": <><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" /><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" /></>,
  "/manage-stories": <><path d="M12 20h9" /><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4z" /></>,
  "/account/stats": <><path d="M3 3v18h18" /><path d="M8 17V9M13 17V5M18 17v-6" /></>,
  "/account/notifications": <><path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9" /><path d="M13.7 21a2 2 0 0 1-3.4 0" /></>,
  "/account/language": <><circle cx="12" cy="12" r="9" /><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18" /></>,
  "/account/genres": <><path d="M20.6 13.4 12 22l-9-9V3h10l7.6 7.6a2 2 0 0 1 0 2.8z" /><circle cx="7.5" cy="7.5" r="1.4" /></>,
  "/account/warnings": <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />,
  "/account/help": <><circle cx="12" cy="12" r="9" /><path d="M9.2 9a2.8 2.8 0 1 1 4.3 2.4c-.9.6-1.5 1.1-1.5 2.1" /><path d="M12 17h.01" /></>,
  "/account/contact": <><rect x="3" y="5" width="18" height="14" rx="2" /><path d="m3 7 9 6 9-6" /></>,
};

export default function AccountPage({ user, onLogout, onSignOut }) {
  const guest = isGuestUser(user);
  const name = user?.display_name || user?.email || "Reader";
  const initial = String(name).trim().charAt(0).toUpperCase() || "R";
  const groups = [
    { title: "Your space", description: "Pick up a read or return to your writing.", links: [["Library", "Your saved stories and collections", "/library"], ["My stories", "Drafts and published work", "/manage-stories"], ["Reading stats", "Your reading activity", "/account/stats"]] },
    { title: "Preferences", description: "Shape the stories and updates you see.", links: [["Notifications", "Choose which updates reach you", "/account/notifications"], ["Language & region", "Set your language and recommendation region", "/account/language"], ["Favourite genres", "Tune story recommendations", "/account/genres"], ["Content warnings", "Manage sensitive content filters", "/account/warnings"]] },
    { title: "Help & support", description: "Find an answer or get in touch with the team.", links: [["Help center", "Answers to common questions", "/account/help"], ["Contact us", "Send a message to Wingsaga support", "/account/contact"]] },
    { title: "Policies", description: "Read how Wingsaga works and protects your data.", links: [["Terms of service", "The rules for using Wingsaga", "/account/terms"], ["Privacy policy", "How account information is handled", "/account/privacy"], ["Cookie preferences", "Review cookie information", "/account/cookies"]] },
  ];

  return (
    <div className="container page account-page more-page">
      <header className="more-hero card-panel">
        <div className="more-avatar" aria-hidden="true">{initial}</div>
        <div className="more-hero-copy">
          <span className="eyebrow">WINGSAGA ACCOUNT</span>
          <h1>{guest ? "Make Wingsaga yours" : `Welcome back, ${name.split(" ")[0]}`}</h1>
          <p className="meta">{guest ? "Sign in to sync your library, preferences, and writing across devices." : user?.email || "Your reading and writing, all in one place."}</p>
        </div>
        <div className="more-hero-actions">
          {guest ? <Link className="btn btn-primary" to="/login">Sign in</Link> : <Link className="btn btn-primary" to="/profile">View profile</Link>}
        </div>
      </header>

      <div className="more-groups-grid">
        {groups.map((group) => (
          <section className="more-group" key={group.title}>
            <div className="more-group-heading"><h2>{group.title}</h2><p className="meta">{group.description}</p></div>
            <nav className="more-menu" aria-label={group.title}>
              {group.links.map(([label, detail, to]) => (
                <Link className="more-menu-item" to={to} key={to}>
                  <span className="more-menu-icon" aria-hidden="true">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" focusable="false">
                      {ACCOUNT_MENU_ICONS[to] || <><circle cx="12" cy="12" r="9" /><path d="M12 8h.01M11 12h1v4h1" /></>}
                    </svg>
                  </span>
                  <span className="more-menu-copy"><strong>{label}</strong><small>{detail}</small></span>
                  <span className="more-menu-chevron" aria-hidden="true">&gt;</span>
                </Link>
              ))}
            </nav>
          </section>
        ))}
      </div>

      {!guest ? <ProfileManagement onLogout={onLogout} /> : null}

      {!guest ? (
        <section className="more-signout card-panel">
          <div><h2>Need a different account?</h2><p className="meta">Sign out from this device and continue with another account.</p></div>
          <button type="button" className="btn btn-ghost" onClick={() => (onSignOut || onLogout)?.()}>Sign out</button>
        </section>
      ) : (
        <div className="more-guest-note"><p className="meta">You can explore stories as a guest. Sign in is needed to save preferences and sync your reading.</p></div>
      )}
    </div>
  );
}
