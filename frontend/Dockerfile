# ── Text-to-SQL Frontend ───────────────────────────────────────────────────
# node:20-alpine; standalone Next.js output; non-root runtime user.
# NEXT_PUBLIC_API_URL is baked at build time (browser-facing URL).
# No secrets are COPY-ed; the URL is the only build arg.
# ───────────────────────────────────────────────────────────────────────────
FROM node:20-alpine AS builder

WORKDIR /app

# Install deps (cached layer)
COPY package.json package-lock.json* ./
RUN npm ci --ignore-scripts

# Receive browser-facing API URL as a build arg (must be reachable from the
# user's browser, not an internal Docker service name).
ARG NEXT_PUBLIC_API_URL=http://localhost:8000
ENV NEXT_PUBLIC_API_URL=${NEXT_PUBLIC_API_URL}

# Build standalone output
COPY . .
RUN npm run build

# ── Runtime stage ──────────────────────────────────────────────────────────
FROM node:20-alpine AS runtime

WORKDIR /app

# Non-root user
RUN addgroup --system --gid 1001 nodejs \
 && adduser  --system --uid 1001 nextjs

# Copy only the standalone output + static assets (public/ may not exist)
COPY --from=builder /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static
RUN mkdir -p public

USER nextjs
EXPOSE 3000
ENV PORT=3000 HOSTNAME=0.0.0.0

CMD ["node", "server.js"]
