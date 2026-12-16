const GITHUB = "https://github.com";

export const pullUrl = (repo: string, pr: number) => `${GITHUB}/${repo}/pull/${pr}`;

/** The posted review on the pull request's conversation page. */
export const reviewUrl = (repo: string, pr: number, githubReviewId: number) =>
  `${pullUrl(repo, pr)}#pullrequestreview-${githubReviewId}`;

/**
 * A line of the pull request's "Files changed" view: GitHub's anchor is "diff-" + the SHA-256 of
 * the path, then "R" + the line on the new side (checked on github.com, 2026-12-16; GitHub does
 * not document it). Without a line it opens the file's diff.
 */
export async function prLineUrl(repo: string, pr: number, path: string, line: number | null): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(path));
  const hash = Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
  return `${pullUrl(repo, pr)}/files#diff-${hash}${line ? `R${line}` : ""}`;
}
