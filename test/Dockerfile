# Keep this version equal to @playwright/test in package.json: each Playwright release
# only runs the browser builds that ship in its own image.
FROM mcr.microsoft.com/playwright:v1.66.1-noble

WORKDIR /work
COPY package.json package-lock.json ./
RUN npm ci
COPY . .

ENTRYPOINT ["npx", "playwright", "test"]
