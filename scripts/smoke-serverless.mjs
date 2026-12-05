// Exercise the packaged handler without AWS requests or credentials.
process.env.PUBLICATION_BUCKET = "offline-smoke-only";
process.env.MODEL_MANIFEST_SHA256 = "a".repeat(64);
process.env.CORS_ORIGINS = "https://smoke.example";
process.env.NODE_ENV = "production";
process.env.AWS_REGION = "eu-north-1";
const { handler } = await import("../.serverless/api/index.mjs");
const response = await handler(
  {
    version: "2.0",
    routeKey: "ANY /{proxy+}",
    rawPath: "/api/health",
    rawQueryString: "",
    headers: { origin: "https://smoke.example" },
    isBase64Encoded: false,
    requestContext: {
      http: {
        method: "GET",
        path: "/api/health",
        protocol: "HTTP/1.1",
        sourceIp: "192.0.2.1",
        userAgent: "offline-smoke",
      },
      stage: "$default",
    },
  },
  { callbackWaitsForEmptyEventLoop: true },
);
if (
  response.statusCode !== 200 ||
  JSON.parse(response.body).mode !== "guest-demo"
)
  throw Error("Packaged Lambda health contract failed");
console.log("Packaged Lambda health/CORS smoke passed without AWS requests");
