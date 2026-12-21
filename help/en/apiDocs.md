# API documentation {#apiDocs}

The documentation of the PowerERP API, for the developers of an integration, a script or an AI agent: every route the server answers, who may call it, its parameters, request and response examples, and its errors. Only the administrator role sees this screen.

**Where:** the page has no menu entry: sign in as an administrator and type its address, `/#/api-docs` after the address of PowerERP (for example `http://localhost:5050/#/api-docs`). Signed out, the address shows the sign-in first, then the page. Another user who types it lands on the dashboard.

The documentation is built by the server from its own routes, so it always matches the version that runs: a new route without documentation makes the tests fail. The descriptions of the operations are in English (the field names are those of the API, often French, such as `cNoFacture`); the screen itself is in English and in French.

The buttons at the top download the same documentation for other tools:

- **OpenAPI**: the OpenAPI 3.1 document (`openapi.json`), for code generators and API tools.
- **Postman collection**: every operation as a Postman request, one folder per module, with saved example answers.
- **Postman environment**: the variables of the collection, `base_url` (the address of PowerERP), `agent_key` and `api_key`. The keys are empty: paste yours in Postman, never in a file you share.

## Contents {#apiDocs.index}

On the left, the groups and their tags (a module, such as *Purchase orders*) with their operations. *PowerERP API* is the API of the screens; *PowerWARE-compatible services (SkyAI)* are the web services SkyAI calls, which keep the PowerWARE contract (XML answers, French messages, the same field names). On a phone, **Contents** opens and closes the list.

**Guide** explains what applies to every operation: how to authenticate, the format of the errors and the list of error codes, the lists (search, filters, sort, pages), and the limits of calls.

### Search {#apiDocs.search}

Shows only the operations whose address, name or method contains the words typed (for example `post invoices` or `lot`). A tag whose name matches keeps all its operations.

## An operation {#apiDocs.operation}

The method and the address, what the operation does, then:

- **Authentication:** for each way of calling the API, whether it is accepted: the session of a signed-in user (with the permission named), an Agent Key (see [API keys](#admin.agentKeys)) and the key of SkyAI (`X-API-Key`).
- **Parameters:** the parts of the address and the parameters of the query string.
- **Request body:** its fields (open **Fields**) and an example.
- **curl:** the same call as a command, ready to copy. It reads the key from an environment variable (`$PERP_AGENT_KEY` or `$ERP_API_KEY`): it never holds a key.
- **Responses:** the answer when it works, with an example, then each error the operation can answer, by HTTP status, with its code and the field it is about.

**Copy** copies an example or the curl command.

The examples come from the demonstration data: the numbers and codes of your data are different. The key shown in the example of a new API key is not a real key.
