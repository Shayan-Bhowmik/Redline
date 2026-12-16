import type { Metadata } from "next";

import { TextPage } from "@/components/site-chrome";
import { CONTACT_URL, REPO_URL } from "@/lib/site";

export const metadata: Metadata = {
  title: "Terms",
  description: "The terms for using Redline, a private student project provided as is.",
};

export default function TermsPage() {
  return (
    <TextPage title="Terms" updated="December 16, 2026">
      <p>
        Redline is a private student project, not a commercial service. By installing the GitHub App or signing in to
        the dashboard, you agree to these terms.
      </p>

      <h2>Who can use it</h2>
      <p>
        Redline is built for its owner&apos;s own repositories. It is not offered to the public, and access can be
        removed at any time.
      </p>

      <h2>No guarantee</h2>
      <p>
        Redline is provided as is, without warranty of any kind. Its rules can miss problems and can flag code that is
        fine. A clean review does not mean a change is safe; keep your own review and testing. The service runs on free
        hosting and may be slow to wake, unavailable, or shut down without notice.
      </p>

      <h2>Your responsibilities</h2>
      <ul>
        <li>Install the GitHub App only on repositories you are allowed to share with it.</li>
        <li>Do not try to break, overload or get around the service&apos;s security.</li>
      </ul>

      <h2>Data</h2>
      <p>
        What Redline stores and for how long is described in the <a href="/privacy/">privacy page</a>.
      </p>

      <h2>Source code</h2>
      <p>
        The source code is published under the <a href={`${REPO_URL}/blob/main/LICENSE`}>Apache License 2.0</a>. That
        license covers the code; these terms cover using the hosted service.
      </p>

      <h2>Changes and contact</h2>
      <p>
        These terms may change; the date at the top shows the latest version. Questions:{" "}
        <a href={CONTACT_URL}>open an issue on GitHub</a>.
      </p>
    </TextPage>
  );
}
