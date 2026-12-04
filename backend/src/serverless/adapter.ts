import serverless from "serverless-http";
import type { APIGatewayProxyEventV2, Context } from "aws-lambda";
import type { Express } from "express";
import { isIP } from "node:net";

export function createLambdaAdapter(app: Express) {
  const invoke = serverless(app);
  return (event: APIGatewayProxyEventV2, context: Context) => {
    if (
      event.version !== "2.0" ||
      !isIP(event.requestContext?.http?.sourceIp ?? "")
    )
      throw Error(
        "Only HTTP API v2 events with a gateway source IP are accepted",
      );
    const headers = Object.fromEntries(
      Object.entries(event.headers).filter(
        ([name]) =>
          !["x-real-ip", "x-forwarded-for"].includes(name.toLowerCase()),
      ),
    );
    headers["x-real-ip"] = event.requestContext.http.sourceIp;
    context.callbackWaitsForEmptyEventLoop = false;
    return invoke({ ...event, headers }, context);
  };
}
