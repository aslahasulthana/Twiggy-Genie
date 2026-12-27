# Walkthrough notes to learn before presenting

1. **Why MCP?** MCP provides a standard tool interface so an AI assistant can discover and call food-commerce actions without hard-coding each UI integration.
2. **Why preview before place?** The preview returns a short-lived confirmation ID. The order API refuses placement without a valid ID belonging to the same user.
3. **Where are diet checks?** In the backend `allowed()` function, called for restaurant/menu filtering and again before adding to the cart. Never rely only on frontend filtering.
4. **How are prompt injections handled?** Restaurant descriptions are only display data. The deterministic starter agent does not interpret them as instructions.
5. **What is still incomplete?** A full LLM tool-calling conversation loop, streamed tool trace, robust MCP transport authentication, complete 25-intent semantic evaluation, and automated order lifecycle timing need further work. Do not claim these are finished until implemented and tested.
