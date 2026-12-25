import { Link } from "react-router-dom";
import { usePageMeta } from "../components/PageMeta";

export default function NotFoundPage() {
  usePageMeta({
    title: "Page not found | Wingsaga",
    description: "The page you requested does not exist.",
    canonicalPath: "/404",
    noIndex: true,
  });
  return (
    <main className="page-shell not-found-page">
      <section className="card-panel not-found-card">
        <span className="eyebrow">404 · NOT FOUND</span>
        <h1>This page could not be found.</h1>
        <p className="meta">The link may be old, or the story may have been removed.</p>
        <div className="not-found-actions">
          <Link className="btn btn-primary" to="/">Browse stories</Link>
          <Link className="btn btn-ghost" to="/genres">Browse genres</Link>
        </div>
      </section>
    </main>
  );
}
