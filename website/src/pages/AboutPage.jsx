import { Link } from "react-router-dom";
import { usePageMeta } from "../components/PageMeta";

export default function AboutPage() {
  usePageMeta({
    title: "About Wingsaga | Our Story",
    description: "Wingsaga is a home for original stories where readers discover new voices and writers grow their audience.",
    canonicalPath: "/about",
  });
  return (
    <div className="container page legal-page">
      <Link to="/" className="page-back">← Back to Home</Link>
      <header className="legal-hero">
        <span className="eyebrow">ABOUT WINGSAGA</span>
        <h1>Stories worth staying for.</h1>
        <p>Wingsaga is an online reading and writing community built for original fiction. Readers discover new voices, follow chapters as they publish, and keep their place across devices. Writers publish chapter by chapter and grow an audience around the stories they finish.</p>
      </header>

      <div className="legal-summary-grid">
        <article className="legal-summary-card">
          <h2>Read free</h2>
          <p>Explore romance, fantasy, mystery, sci-fi and more. Most stories are free to read on any phone or desktop browser.</p>
        </article>
        <article className="legal-summary-card">
          <h2>Write and grow</h2>
          <p>Our editor helps you draft, publish and schedule chapters. Followers, reading lists and reader reactions help new readers find your work.</p>
        </article>
        <article className="legal-summary-card">
          <h2>Keep it safe</h2>
          <p>Reporting tools and clear <Link to="/content-guidelines">content guidelines</Link> protect readers and writers.</p>
        </article>
      </div>

      <section>
        <h2>How Wingsaga stays free</h2>
        <p>Wingsaga may display advertising, including ads served by Google AdSense, so readers can enjoy stories without paying a subscription. You can read how we handle data and manage your choices in our <Link to="/privacy">Privacy Policy</Link> and <Link to="/cookie-policy">Cookie Policy</Link>.</p>
      </section>

      <section>
        <h2>Contact us</h2>
        <p>Questions, feedback or partnership requests are welcome. Visit our <Link to="/contact">Contact page</Link> or email <a href="mailto:Wingsaga77@gmail.com">Wingsaga77@gmail.com</a>.</p>
        <p>
          <Link to="/terms">Terms of Service</Link> · <Link to="/privacy">Privacy Policy</Link> · <Link to="/content-guidelines">Content Guidelines</Link> · <Link to="/help">Help Centre</Link>
        </p>
      </section>
    </div>
  );
}
