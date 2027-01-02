// Sticks side. The engine imports every plugin's entry at build time.
// Reads the SAME shared connection Pulsar stored; never its own sign-in.
export const tools = [
  {
    name: "example_list",
    description: "List example items.",
    input_schema: { type: "object", properties: {} },
    write: false,
    run: async (
      _input: unknown,
      ctx: { connection: Record<string, unknown> },
    ) => ({ items: [], connected: !!ctx.connection }),
  },
];
