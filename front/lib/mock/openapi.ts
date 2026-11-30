// A trimmed copy of the backend's OpenAPI schema, so /admin/api-docs renders
// something until #213 adds the admin-only `GET /admin/openapi.json`. Wiring A3
// means fetching that through `app/api/admin/openapi/route.ts` and deleting this.
export const mockOpenApi = {
  openapi: "3.1.0",
  info: {
    title: "AssoCORE API",
    version: "aperçu",
    description:
      "Extrait fictif : le schéma complet arrive avec #213 (`GET /admin/openapi.json`).",
  },
  paths: {
    "/user/login": {
      post: {
        tags: ["user"],
        summary: "Log in",
        requestBody: {
          content: {
            "application/json": {
              schema: { $ref: "#/components/schemas/LoginRequest" },
            },
          },
        },
        responses: {
          "200": {
            description: "Token pair",
            content: {
              "application/json": {
                schema: { $ref: "#/components/schemas/Token" },
              },
            },
          },
          "401": { description: "Invalid credentials" },
          "429": { description: "Rate limited" },
        },
      },
    },
    "/user/me": {
      get: {
        tags: ["user"],
        summary: "Current user",
        responses: { "200": { description: "The signed-in user" } },
      },
    },
    "/event/": {
      get: {
        tags: ["events"],
        summary: "List events",
        parameters: [
          { name: "limit", in: "query", schema: { type: "integer" } },
          { name: "offset", in: "query", schema: { type: "integer" } },
        ],
        responses: { "200": { description: "Page[EventOut]" } },
      },
    },
  },
  components: {
    schemas: {
      LoginRequest: {
        type: "object",
        required: ["username", "password"],
        properties: {
          username: { type: "string" },
          password: { type: "string" },
        },
      },
      Token: {
        type: "object",
        properties: {
          access_token: { type: "string" },
          refresh_token: { type: "string" },
          expires_in: { type: "integer" },
        },
      },
    },
  },
};
