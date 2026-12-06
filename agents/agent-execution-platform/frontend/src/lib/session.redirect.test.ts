import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { QueryClient } from "@tanstack/react-query";
import { expect, it } from "vitest";
import { createSessionClient } from "./session";
import { federationSession } from "../test/federation-fixtures";

it.each([307, 308])(
  "refuses a real HTTP %s credential redirect without sending its body to the target",
  async (status) => {
    let uploads = 0,
      targets = 0,
      logouts = 0;
    const server = createServer((request, response) => {
      request.resume();
      if (request.url === "/v1/session") {
        response.writeHead(200, { "Content-Type": "application/json" });
        response.end(JSON.stringify(federationSession()));
      } else if (request.url === "/v1/credential") {
        uploads += 1;
        response.writeHead(status, { Location: "/v1/target" });
        response.end();
      } else if (request.url === "/v1/target") {
        targets += 1;
        response.writeHead(200, { "Content-Type": "application/json" });
        response.end("{}");
      } else if (request.url === "/auth/logout") {
        response.writeHead(303, { Location: "/signed-out" });
        response.end();
      } else if (request.url === "/signed-out") {
        logouts += 1;
        response.writeHead(200);
        response.end();
      } else {
        response.writeHead(404);
        response.end();
      }
    });
    await new Promise<void>((resolve) =>
      server.listen(0, "127.0.0.1", resolve),
    );
    const origin = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
    const queries = new QueryClient();
    const client = createSessionClient(queries, (input, init) =>
      fetch(new URL(String(input), origin), init),
    );
    try {
      await client.bootstrap();
      await expect(
        client.mutate(
          "/v1/credential",
          { client_secret: "synthetic-redirect-value" },
          "synthetic-key-0001",
        ),
      ).rejects.toMatchObject({ status: null });
      expect(uploads).toBe(1);
      expect(targets).toBe(0);
      await client.logout();
      expect(logouts).toBe(1);
    } finally {
      client.dispose();
      queries.clear();
      await new Promise<void>((resolve, reject) =>
        server.close((error) => (error ? reject(error) : resolve())),
      );
    }
  },
);
