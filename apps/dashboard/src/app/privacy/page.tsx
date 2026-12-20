import type { Metadata } from "next";

import { TextPage } from "@/components/site-chrome";
import { CONTACT_URL } from "@/lib/site";

export const metadata: Metadata = {
  title: "Privacy",
  description: "What Redline stores about you and your repositories, for how long, and who processes it.",
};

// Each statement here matches the code: keep it, the terms page and the README's Terms and Privacy sections in step when storage, retention or sign-in change.
export default function PrivacyPage() {
  return (
    <TextPage title="Privacy" updated="December 16, 2026">
      <p>
        Redline is a private student project. Only the owner and people the owner installs it for use it. This page says
        what it stores and why. There is no advertising, no tracking and no visitor analytics.
      </p>

      <h2>What Redline stores</h2>
      <ul>
        <li>
          <strong>Your GitHub account:</strong> your GitHub user ID, login name and avatar address, saved when you sign
          in, and which repositories GitHub says you can see.
        </li>
        <li>
          <strong>Repositories and settings:</strong> the account and repository names where the GitHub App is
          installed, and the review settings chosen for each.
        </li>
        <li>
          <strong>Reviews:</strong> for each reviewed pull request, its number, commit, status, the summary Redline
          posted, and each finding (file, line, rule, severity, message and suggested fix). Values that look like
          secrets are masked before anything is stored or logged.
        </li>
        <li>
          <strong>Webhook and job records:</strong> the ID of each event GitHub sends, so the same event is not reviewed
          twice, and a queue entry per review naming the repository, pull request number and commit.
        </li>
      </ul>
      <p>
        Redline does not store your code. The lines shown around a finding are read from GitHub when you open a review
        and are not saved. Redline never runs the code it reviews.
      </p>

      <h2>How long it is kept</h2>
      <ul>
        <li>Reviews and their findings: deleted after 90 days.</li>
        <li>Webhook records: deleted after 7 days.</li>
        <li>Your account, repository settings and queue entries: until the owner deletes them or the project is shut down.</li>
      </ul>

      <h2>Cookies and sign-in</h2>
      <p>
        Signing in sets one cookie on the Redline API, <code>redline_oauth</code>. It holds a one-time check value
        between leaving for GitHub and coming back, and it expires within 10 minutes. It is needed to sign in safely,
        so there is no cookie banner. After sign-in, your session is a token kept in the page&apos;s memory for at
        most one hour; closing or reloading the page ends it. While you sign in, the browser&apos;s session storage also
        holds the dashboard page you were heading to, and it is cleared when you arrive. The site sets no other cookies
        and uses no analytics.
      </p>

      <h2>Who processes the data</h2>
      <ul>
        <li>GitHub: sign-in and the pull requests Redline reviews.</li>
        <li>Render: runs the Redline API.</li>
        <li>Supabase: hosts the database.</li>
        <li>Vercel: hosts this website.</li>
      </ul>
      <p>These providers may keep their own logs, such as IP addresses, under their own privacy policies.</p>

      <h2>Your choices</h2>
      <p>
        You can uninstall the GitHub App or revoke its access in your GitHub settings at any time. To ask what is stored
        about you, or to have it deleted, <a href={CONTACT_URL}>open an issue on GitHub</a>. Do not put private
        information in the issue itself.
      </p>
    </TextPage>
  );
}
