import { Link } from "react-router-dom";

export default function PlaceholderPage({ title, blurb }) {
  return (
    <div className="full-bleed">
      <div className="full-bleed-inner page">
        <h1 style={{ fontFamily: "var(--serif)", fontSize: "2rem" }}>{title}</h1>
        <p className="meta" style={{ maxWidth: 520 }}>
          {blurb ||
            "This section is being prepared. Content will appear here when it is ready."}
        </p>
        <Link className="btn btn-primary" to="/" style={{ marginTop: 16 }}>
          Browse Free Books
        </Link>
      </div>
    </div>
  );
}
