import {
  defineRailway,
  github,
  preserve,
  project,
  ref,
  service,
  volume,
} from "railway/iac";

// Optional operator-applied configuration. Nothing here deploys on npm/build.
export default defineRailway(() => {
  const data = volume("investing-hub-data", {
    region: "europe-west4",
    sizeMB: 1024,
  });
  const source = github("GorkemErtas/Investing-Hub", { branch: "main" });
  const deploy = {
    restartPolicyType: "ON_FAILURE" as const,
    restartPolicyMaxRetries: 10,
    drainingSeconds: 20,
    sleepApplication: false,
  };
  const build = {
    builder: "DOCKERFILE" as const,
    dockerfilePath: "Dockerfile",
  };
  const ml = service("ml", {
    source,
    build,
    replicas: { "europe-west4": 1 },
    healthcheck: "/health",
    healthcheckTimeout: 120,
    deploy: { ...deploy, requiredMountPath: "/data", overlapSeconds: 0 },
    networking: {
      privateNetworkEndpoint: "ml",
      serviceDomains: {},
      customDomains: {},
      tcpProxies: {},
    },
    volumeMounts: { "/data": data },
    env: {
      RUNTIME_TARGET: "railway-ml",
      ML_INSTALL_TORCH: { value: "false", preserveExisting: true },
      PORT: "8080",
      ML_INTERNAL_TOKEN: preserve(),
      ML_DATA_DIR: { value: "/data/ml", preserveExisting: true },
      // Import and verify existing artifacts before explicitly enabling either job.
      ML_DAILY_ENABLED: { value: "false", preserveExisting: true },
      ML_MINUTE_ENABLED: { value: "false", preserveExisting: true },
    },
  });
  const backend = service("backend", {
    source,
    build,
    deploy,
    replicas: { "europe-west4": 1 },
    healthcheck: "/api/health",
    healthcheckTimeout: 120,
    networking: {
      privateNetworkEndpoint: "backend",
      serviceDomains: {},
      customDomains: {},
      tcpProxies: {},
    },
    volumeMounts: {},
    env: {
      RUNTIME_TARGET: "railway-backend",
      NODE_ENV: "production",
      PORT: "5000",
      BIND_HOST: "::",
      TRUST_EDGE_PROXY: "true",
      TRUST_RAILWAY_PROXY: "false",
      FORECAST_PROVIDER: "http",
      ML_INTERNAL_URL: "http://ml.railway.internal:8080",
      ML_INTERNAL_TOKEN: ref(ml, "ML_INTERNAL_TOKEN"),
      ML_TIMEOUT_MS: "1500",
      CORS_ORIGINS: preserve(),
      MONGO_URI: preserve(),
      JWT_SECRET: preserve(),
      SMTP_URL: preserve(),
      BREVO_API_KEY: preserve(),
      EMAIL_FROM: preserve(),
      FIREBASE_ENABLED: preserve(),
      PRICE_ALERTS_ENABLED: preserve(),
    },
  });
  const frontend = service("frontend", {
    source,
    build,
    deploy,
    replicas: { "europe-west4": 1 },
    healthcheck: "/health",
    healthcheckTimeout: 120,
    volumeMounts: {},
    env: {
      RUNTIME_TARGET: "railway-frontend",
      PORT: "8080",
      BACKEND_HOST: ref(backend, "RAILWAY_PRIVATE_DOMAIN"),
      BACKEND_PORT: ref(backend, "PORT"),
    },
  });
  return project("Investing Hub", {
    resources: [frontend, backend, ml, data],
  });
});
