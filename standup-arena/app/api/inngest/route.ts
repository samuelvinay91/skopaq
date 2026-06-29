import { serve } from "inngest/next";
import { inngest } from "../../../inngest/client";
import { functions } from "../../../inngest/functions";

// Inngest serve endpoint. Sync this URL in the Inngest dashboard:
//   https://<your-app>/api/inngest
export const { GET, POST, PUT } = serve({
  client: inngest,
  functions,
});
