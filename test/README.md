# End-to-end tests

Playwright tests that drive the production Docker image in a real browser. You need only
Docker, running:

```bash
test/run.sh                  # everything
test/run.sh -g "heatmap"     # any `playwright test` options
```

This builds the images, runs the tests and removes what it created. It exits non-zero if
the build or any test fails. For each failure, `test/test-results/` has a screenshot, the
app's log and a trace, which `npx playwright show-trace <trace.zip>` opens.

## How it works

`docker-compose.test.yml` starts the app, waits until its health check passes, then starts
Playwright. Each test runs in its own copy of the app container, with an empty database
volume and `LLM_MOCK=true` (see `docker.ts`). So tests can run in any order and in
parallel, and can stop, restart or replace their app. To do this the Playwright container
is given the Docker socket, which is full control of Docker on your machine.

No ports are published and every run has its own names, so a running FinAlly, its data and
your `.env` are not touched.

## Writing tests

- Import `test` from `fixtures.ts`, not from `@playwright/test`, to get the app container.
- Prices are random. Compute expected amounts from the fill price in the response.
- Match text exactly. `getByText("connected")` also finds "disconnected".
- Wait for a condition, never for a fixed time.
- The Playwright versions in `package.json` and `Dockerfile` must be equal.
