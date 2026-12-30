const { execFile } = require("node:child_process");
const path = require("node:path");

// Keep Playwright responsive while the real settings handler runs.
module.exports = async function settings(env, payload) {
  const input = JSON.stringify(payload);
  const output = await new Promise((resolve, reject) => {
    const child = execFile(
      "python",
      [path.join(__dirname, "rpc.py")],
      { env },
      (error, stdout) => (error ? reject(error) : resolve(stdout)),
    );
    child.stdin.on("error", reject);
    child.stdin.end(input);
  });
  return JSON.parse(output);
};
