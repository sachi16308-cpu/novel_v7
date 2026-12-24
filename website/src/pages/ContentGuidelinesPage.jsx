import { Link } from "react-router-dom";
import { usePageMeta } from "../components/PageMeta";

const RULES = [
  {
    title: "Respect other people",
    body: "No harassment, hate speech, threats, bullying or targeted humiliation. No sharing another person's private information without permission.",
  },
  {
    title: "Protect minors",
    body: "Content that sexualises minors or endangers children is not allowed. Stories labelled 18+ stay behind age restrictions and must not be accessed by readers under 18.",
  },
  {
    title: "Publish only your own work",
    body: "Do not upload content that copies, republishes or translates another person's work without permission. Report plagiarism through the report tool on the story page.",
  },
  {
    title: "No illegal or deceptive content",
    body: "No fraud, scams, phishing, malware links or impersonation. No illegal sexual material or non-consensual intimate imagery.",
  },
  {
    title: "Label mature content",
    body: "Use content warnings for violence, strong language, sexual content, gore, abuse or suicide themes so readers can choose what to read.",
  },
  {
    title: "Keep it readable",
    body: "Do not spam, post misleading titles or use the catalogue to promote unrelated sites. Repeated abuse may be removed and can lead to account suspension.",
  },
];

export default function ContentGuidelinesPage() {
  usePageMeta({
    title: "Content Guidelines | Wingsaga",
    description: "Rules for publishing stories and behaving safely on Wingsaga.",
    canonicalPath: "/content-guidelines",
  });
  return (
    <div className="container page legal-page">
      <Link to="/" className="page-back">← Back to Home</Link>
      <header className="legal-hero">
        <span className="eyebrow">COMMUNITY · CONTENT GUIDELINES</span>
        <h1>Content Guidelines</h1>
        <p>These rules keep Wingsaga a safe and welcoming place to read and write. They apply to stories, profiles, comments, reviews and messages.</p>
      </header>
      <div className="legal-summary-grid">
        {RULES.map((rule) => (
          <article className="legal-summary-card" key={rule.title}>
            <h2>{rule.title}</h2>
            <p>{rule.body}</p>
          </article>
        ))}
      </div>
      <section>
        <h2>Reporting and enforcement</h2>
        <p>Use the report button on any story or profile to tell our moderation team about a violation. We may remove content, limit features, suspend or close accounts that break these guidelines or our <Link to="/terms">Terms of Service</Link>.</p>
        <p>Questions about these guidelines? <Link to="/contact">Contact us</Link> or email <a href="mailto:Wingsaga77@gmail.com">Wingsaga77@gmail.com</a>.</p>
      </section>
    </div>
  );
}
