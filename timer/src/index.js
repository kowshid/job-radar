// Starts the GitHub workflows on time. Cloudflare runs cron times in UTC.
//
// GitHub has a scheduler too, but it can start hours late around midnight UTC,
// so there it is only the backup.

const WORKFLOWS = {
  "0 23 * * *": "collect.yml", // read the career pages
  "57 23 * * *": "send.yml", // get ready, wait for 00:00 and send the email
};

export default {
  async scheduled(event, env) {
    const workflow = WORKFLOWS[event.cron];
    if (!workflow) throw new Error(`No workflow belongs to ${event.cron}`);
    await start(workflow, env);
    console.log(`Started ${workflow}`);
  },
};

export async function start(workflow, env, pause = 5000) {
  const url = `https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/${workflow}/dispatches`;
  let problem;
  for (let attempt = 1; attempt <= 3; attempt++) {
    try {
      const response = await fetch(url, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${env.GITHUB_TOKEN}`,
          Accept: "application/vnd.github+json",
          "User-Agent": "job-radar-timer",
        },
        body: JSON.stringify({ ref: "main" }),
      });
      if (response.ok) return;
      problem = `GitHub answered ${response.status}: ${await response.text()}`;
      if (response.status < 500 && response.status !== 429) break; // trying again won't help
    } catch (error) {
      problem = `Could not reach GitHub: ${error.message}`;
    }
    if (attempt < 3) await new Promise((resolve) => setTimeout(resolve, pause));
  }
  throw new Error(problem);
}
