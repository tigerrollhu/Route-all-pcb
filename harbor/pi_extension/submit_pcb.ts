import { Type } from "@earendil-works/pi-ai";
import { defineTool, type ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { submit } from "./client.mjs";

export default function (pi: ExtensionAPI) {
  pi.registerTool(defineTool({
    name: "submit_pcb",
    label: "Submit PCB",
    description: "Submit one final .kicad_pcb from /work. Acceptance ends this attempt permanently.",
    parameters: Type.Object({ path: Type.String({ description: "Example: /work/final.kicad_pcb" }) }),
    async execute(_id, { path }, signal, _update, ctx) {
      const receipt = await submit(path, signal);
      ctx.abort?.(); // stop the tool loop before it requests another completion
      ctx.shutdown();
      return { content: [{ type: "text", text: "Accepted " + JSON.stringify(receipt) }], details: receipt };
    },
  }));
}
