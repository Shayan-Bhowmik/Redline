/** What Redline checks, for the landing page (static: the page must work with no backend). */
export const COVERAGE = [
  { family: "Terraform", prefix: "TF", rules: 6, examples: ["TF001 port open to the internet", "TF002 IAM wildcard"] },
  { family: "GitHub Actions", prefix: "GHA", rules: 7, examples: ["GHA001 action not pinned to a SHA", "GHA004 untrusted input in run"] },
  { family: "Dockerfiles", prefix: "DKR", rules: 4, examples: ["DKR001 runs as root", "DKR004 secret in ENV or ARG"] },
  { family: "Secrets", prefix: "SEC", rules: 4, examples: ["SEC001 AWS access key", "SEC002 private key"] },
  { family: "Python", prefix: "PY", rules: 4, examples: ["PY001 eval or exec", "PY002 shell=True"] },
];

export const RULE_COUNT = COVERAGE.reduce((sum, c) => sum + c.rules, 0);
