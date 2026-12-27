/** Runs copies of the app container through the Docker Engine API. */

import { request } from "node:http";
import { connect, createServer, type AddressInfo, type Server } from "node:net";

const PROJECT = process.env.E2E_PROJECT;
const START_TIMEOUT_MS = 30_000;

interface Template {
  image: string;
  env: string[];
  network: string;
}

function docker(method: string, path: string, body?: unknown): Promise<string> {
  return new Promise((resolve, reject) => {
    const req = request(
      {
        socketPath: "/var/run/docker.sock",
        method,
        path,
        headers: { "Content-Type": "application/json" },
      },
      (res) => {
        const chunks: Buffer[] = [];
        res.on("data", (chunk) => chunks.push(chunk));
        res.on("error", reject);
        res.on("end", () => {
          const text = unframe(Buffer.concat(chunks)).toString();
          if (res.statusCode! < 400) resolve(text);
          else reject(new Error(`Docker: ${method} ${path}: ${res.statusCode} ${text}`));
        });
      }
    );
    req.on("error", reject);
    req.end(body === undefined ? undefined : JSON.stringify(body));
  });
}

/**
 * Container output comes in frames: the stream number, three zero bytes, the length in
 * four bytes, then the text. Anything else, such as JSON, is returned unchanged.
 */
function unframe(data: Buffer): Buffer {
  const parts: Buffer[] = [];
  let start = 0;
  while (start + 8 <= data.length && data[start] <= 2 && data[start + 1] === 0) {
    const end = start + 8 + data.readUInt32BE(start + 4);
    parts.push(data.subarray(start + 8, end));
    start = end;
  }
  return start === 0 ? data : Buffer.concat(parts);
}

/** What to copy from the "app" service of docker-compose.test.yml. */
async function loadTemplate(): Promise<Template> {
  if (!PROJECT) throw new Error("E2E_PROJECT is not set. Run the tests with test/run.sh");
  const label = [`com.docker.compose.project=${PROJECT}`, "com.docker.compose.service=app"];
  const filters = encodeURIComponent(JSON.stringify({ label }));
  const [found] = JSON.parse(await docker("GET", `/containers/json?filters=${filters}`));
  if (!found) throw new Error(`No running app service in compose project ${PROJECT}`);
  const app = JSON.parse(await docker("GET", `/containers/${found.Id}/json`));
  return {
    image: app.Image,
    env: app.Config.Env,
    network: Object.keys(app.NetworkSettings.Networks)[0],
  };
}

/**
 * Forward a local port to the container, like `docker run -p` does for real users. A
 * container can get another IP address each time it starts, while the browser goes on
 * using the one it looked up first, which may by then belong to another test's app.
 */
async function publish(host: string): Promise<Server> {
  const server = createServer((client) => {
    const upstream = connect(8000, host);
    client.pipe(upstream).pipe(client);
    client.on("error", () => upstream.destroy()).on("close", () => upstream.destroy());
    upstream.on("error", () => client.destroy()).on("close", () => client.destroy());
  });
  await new Promise<void>((resolve, reject) => {
    server.on("error", reject).listen(0, "127.0.0.1", resolve);
  });
  return server;
}

/** An app container with its own database volume, which starts out empty. */
export class AppContainer {
  readonly url: string;

  private constructor(
    private readonly name: string,
    private readonly template: Template,
    private readonly server: Server
  ) {
    this.url = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  }

  static async start(id: string): Promise<AppContainer> {
    const name = `${PROJECT}-${id}`;
    const app = new AppContainer(name, await loadTemplate(), await publish(name));
    try {
      await docker("POST", "/volumes/create", { Name: app.name, Labels: app.labels });
      await app.run();
    } catch (error) {
      await app.remove();
      throw error;
    }
    return app;
  }

  /** Stop the server. Connected browsers lose their price stream. */
  async stop() {
    await docker("POST", `/containers/${this.name}/stop?t=5`);
  }

  /** Start the server again after stop(). */
  async resume() {
    await docker("POST", `/containers/${this.name}/start`);
    await this.ready();
  }

  /** `docker restart`: the same container again. */
  async restart() {
    await this.stop();
    await this.resume();
  }

  /** What the stop and start scripts do: a new container on the same volume. */
  async replace() {
    await this.stop();
    await docker("DELETE", `/containers/${this.name}`);
    await this.run();
  }

  /** Run SQL on the app's database, for states that trading alone cannot guarantee. */
  async sql(statement: string) {
    const script =
      "import sqlite3, sys; from app.database import DB_PATH; " +
      "db = sqlite3.connect(DB_PATH, timeout=10); db.execute(sys.argv[1]); db.commit()";
    const { Id } = JSON.parse(
      await docker("POST", `/containers/${this.name}/exec`, {
        AttachStdout: true,
        AttachStderr: true,
        Cmd: ["uv", "run", "--no-sync", "python", "-c", script, statement],
      })
    );
    const output = await docker("POST", `/exec/${Id}/start`, { Detach: false });
    const { ExitCode } = JSON.parse(await docker("GET", `/exec/${Id}/json`));
    if (ExitCode !== 0) throw new Error(`SQL failed: ${output}`);
  }

  async logs(): Promise<string> {
    return docker("GET", `/containers/${this.name}/logs?stdout=1&stderr=1`);
  }

  async remove() {
    this.server.close();
    await docker("DELETE", `/containers/${this.name}?force=1`).catch(ignoreMissing);
    await docker("DELETE", `/volumes/${this.name}`).catch(ignoreMissing);
  }

  /** run.sh finds leftovers by this label. */
  private get labels() {
    return { "finally.e2e": PROJECT };
  }

  private async run() {
    await docker("POST", `/containers/create?name=${this.name}`, {
      Image: this.template.image,
      Env: this.template.env,
      Labels: this.labels,
      HostConfig: {
        NetworkMode: this.template.network,
        Mounts: [{ Type: "volume", Source: this.name, Target: "/app/db" }],
      },
    });
    await docker("POST", `/containers/${this.name}/start`);
    await this.ready();
  }

  /** Wait until the server answers. Docker's own health check only runs every 5s. */
  private async ready() {
    const deadline = Date.now() + START_TIMEOUT_MS;
    while (Date.now() < deadline) {
      const healthy = await fetch(`${this.url}/api/health`, {
        signal: AbortSignal.timeout(2_000),
      }).then((res) => res.ok, () => false);
      if (healthy) return;
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
    throw new Error(`${this.name} did not become ready. Logs:\n${await this.logs()}`);
  }
}

function ignoreMissing(error: Error) {
  if (!/: 404 /.test(error.message)) throw error;
}
