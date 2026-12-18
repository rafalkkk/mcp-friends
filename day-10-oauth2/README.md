# FastAPI hosting permission-protected MCP servers

This project exposes two MCP servers through one FastAPI process:

- `http://127.0.0.1:8000/random_quotes/mcp`
- `http://127.0.0.1:8000/database/mcp`

GitHub is the upstream identity provider. FastMCP exposes the OAuth
authorization-server and protected-resource metadata expected by MCP clients,
brokers GitHub's authorization-code flow, and issues OAuth access tokens for
the MCP endpoints. The GitHub token verifies the user's identity; permissions
in `users.json` decide which MCP the user may access.

## 1. Register a GitHub OAuth App

1. In GitHub, open **Settings → Developer settings → OAuth Apps → New OAuth
   App**.
2. Set the homepage URL to `http://127.0.0.1:8000`.
3. Set the authorization callback URL to
   `http://127.0.0.1:8000/auth/callback`. It must match
   `GITHUB_REDIRECT_URI` and use the same host as `PUBLIC_BASE_URL`.
4. Register the app, copy its **Client ID**, and generate a **Client Secret**.

The app requests the GitHub `read:user` scope to get the account ID and login.
It does not request repository access. Do not commit the Client Secret.

## 2. Configure local secrets

Copy `.env.example` to `.env`, then enter the Client ID and Client Secret from
GitHub. Generate a signing secret:

```bash
uv run --locked python -c 'import secrets; print(secrets.token_urlsafe(48))'
```

Use the output for `JWT_SECRET`. It must be at least 32 characters.
`PUBLIC_BASE_URL` must be the exact public origin clients use, including
scheme, hostname, and port. The callback URI must use that same origin.
`.env` is ignored by Git.

The example `.env` values are placeholders. Never start the server with those
values. The application loads `.env` on startup using `python-dotenv`; existing
process environment variables take precedence. If `.env` is absent or does not
provide a required value, the application uses the process environment and
raises a clear error if that value is missing there too.

For example, if clients connect to `http://127.0.0.1:8000`, use that exact
origin in `PUBLIC_BASE_URL`, `GITHUB_REDIRECT_URI`, and the callback URL in the
GitHub OAuth App. `localhost` and `127.0.0.1` are different hosts.

## 3. Configure user access and auto-registration

By default, `AUTO_REGISTER=false` and only GitHub accounts already listed in
[`users.json`](./users.json) can access the MCPs. To automatically add a GitHub
account when it first makes an authenticated MCP request after OAuth, set this
in `.env`:

```dotenv
AUTO_REGISTER=true
```

New users receive only `RANDOM_QUOTES_PERM`; they are not granted database
access. Add `DATABASES_PERM` manually to the user's entry if database access is
intended. Set `AUTO_REGISTER=false` to turn off future automatic registration;
existing users and their permissions are not removed.

An entry in `users.json` looks like this:

```json
{
  "users": [
    {
      "github_id": 12345678,
      "username": "your-github-login",
      "permissions": ["RANDOM_QUOTES_PERM"]
    }
  ]
}
```

The numeric GitHub ID is the identity key; usernames can change. To find the
ID, open `https://api.github.com/users/YOUR_GITHUB_LOGIN` and read the `id`
field.

Supported permissions:

- `RANDOM_QUOTES_PERM` grants access to `/random_quotes/mcp`.
- `DATABASES_PERM` grants access to `/database/mcp`.

Assign both values to grant both MCPs. The user file is checked on each MCP
request, so permission changes take effect immediately. Newly auto-registered
users receive HTTP 403 when trying to access Database.

The user file is atomically replaced when registering a new account. This
implementation is intended for one server process. For multiple workers or
server instances, use shared OAuth client/token storage and a transactional
database for the ACL.

## 4. Start the server and connect an MCP client

From this directory, start the app. It reads `.env` itself:

```bash
uv run python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Configure both servers in VS Code:

```json
{
  "servers": {
    "random-quotes-api": {
      "type": "http",
      "url": "http://127.0.0.1:8000/random_quotes/mcp"
    },
    "database-api": {
      "type": "http",
      "url": "http://127.0.0.1:8000/database/mcp"
    }
  }
}
```

On its first connection, an OAuth-capable MCP client receives HTTP `401` with
a `WWW-Authenticate` challenge pointing to Protected Resource Metadata. It
discovers the authorization server, dynamically registers as an OAuth client,
and opens GitHub authorization in a browser. The callback configured in the
GitHub OAuth App is the server callback (`/auth/callback`); the MCP client's
own callback URI is registered dynamically and is separate. After authorization
the client obtains its own Bearer token from the authorization server; no token
needs to be copied into VS Code settings.

Both MCPs share one authorization server at the API origin. The OAuth provider
accepts only the two configured MCP resource URLs (and their parent mount URLs),
then issues tokens for the shared API resource rooted at that origin. The
middleware still checks `users.json` on every request and enforces the distinct
permission for each MCP.

Protected Resource Metadata is available at:

- `/.well-known/oauth-protected-resource/random_quotes/mcp`
- `/.well-known/oauth-protected-resource/database/mcp`
- Parent-path and origin-root metadata routes are also served for clients that
  probe those common discovery locations.

Authorization Server Metadata is available at
`/.well-known/oauth-authorization-server`.

## Authorization behavior and logging

- Missing, invalid, or expired Bearer tokens receive HTTP `401` with the
  resource metadata URL in the `WWW-Authenticate` header.
- A valid token without permission for the requested MCP receives HTTP `403`.
- The current permission file is checked on every request.
- FastMCP handles OAuth metadata, dynamic client registration, PKCE,
  authorization-code exchange, token refresh, and the GitHub callback.
- The app emits tagged `OAuth trace` entries (`[A]`–`[L]`, `[MCP]`, and
  `[ACL]`) for protocol requests, responses, and GitHub token verification.
  Entries include the path and communicating roles; response entries include
  the HTTP status. This makes the server-side flow easier to match against
  client logs.
- Query strings are omitted from the app's trace lines and redacted in Uvicorn
  access and `httpx2` request logs because OAuth callback URLs contain one-time
  codes and state.
- The app also logs auto-registration and denied MCP access. Do not enable
  third-party HTTP logging that prints authorization headers, OAuth codes, or
  tokens.

In production, serve the app only over HTTPS and store secrets in a deployment
secret manager.

## Troubleshooting

The callback and OAuth discovery metadata must use the same scheme, host, and
port as `PUBLIC_BASE_URL`. Set `PUBLIC_BASE_URL`, `GITHUB_REDIRECT_URI`, and
the GitHub OAuth App callback URL consistently, then restart the app.

If a client reports a discovery 404, use the same host configured in
`PUBLIC_BASE_URL` and verify these routes are reachable:

- `/.well-known/oauth-protected-resource/random_quotes/mcp`
- `/.well-known/oauth-protected-resource/database/mcp`
- `/.well-known/oauth-authorization-server`


## Detailed protocol flow


```mermaid
sequenceDiagram
    autonumber
    actor U as Użytkownik
    participant C as Klient MCP
    participant B as Przeglądarka
    participant R as Serwer zasobu FastAPI
    participant AS as Serwer autoryzacji
    participant GH as GitHub
    participant DB as MCP Database

    C->>R: POST /database/mcp [MCP]
    R-->>C: 401 OAuth challenge [A]

    C->>R: GET metadata Protected Resource [B]
    R-->>C: Metadane zasobu, 200 [B]
    C->>AS: GET metadata Authorization Server [B]
    AS-->>C: Metadane endpointów OAuth, 200 [B]

    C->>AS: POST /register [C]
    AS-->>C: Rejestracja klienta, 201 [C]

    C->>B: Rozpocznij logowanie OAuth
    B->>AS: GET /authorize [D]
    AS-->>B: Przekierowanie, 302 [D]

    B->>AS: GET /consent [E]
    AS-->>B: Strona zgody, 200 [E]
    U->>B: Zatwierdza zgodę
    B->>AS: POST /consent [E]
    AS-->>B: Przekierowanie do logowania GitHub, 302 [E]

    B->>GH: Logowanie użytkownika
    GH-->>B: Przekierowanie do callbacku aplikacji
    B->>AS: GET /auth/callback [F]
    AS->>GH: POST /login/oauth/access_token [httpx2]
    GH-->>AS: Token GitHub, 200 [httpx2]
    AS-->>B: Przekierowanie do callbacku klienta MCP, 302 [G]

    C->>AS: POST /token [H]
    AS-->>C: Token aplikacji, 200 [H]

    C->>R: POST /database/mcp z tokenem [MCP]
    R->>GH: Weryfikacja tokenu [I]
    GH-->>R: Token poprawny [I]
    R->>DB: Utworzenie transportu MCP
    R-->>C: Odpowiedź MCP, 200 [J]

    C->>R: POST /database/mcp — powiadomienie [MCP]
    R->>GH: Weryfikacja tokenu [I]
    GH-->>R: Token poprawny [I]
    R-->>C: Przyjęto powiadomienie, 202 [K]

    C->>R: GET /database/mcp — otwarcie strumienia [MCP]
    R->>GH: Weryfikacja tokenu [I]
    GH-->>R: Token poprawny [I]
    R-->>C: Strumień otwarty, 200 [L]

    loop Dalsze żądania MCP
        C->>R: POST /database/mcp [MCP]
        R->>GH: Weryfikacja tokenu [I]
        GH-->>R: Token poprawny [I]
        R-->>C: Odpowiedź MCP, 200 [J]
    end

```

### 1. 14:18:29.116 — Próba połączenia bez tokenu
> ```text
> 14:18:29.116 [MCP] POST /database/mcp
> 14:18:29.116 [A] response 401
> HTTP POST /database/mcp — 401 Unauthorized
> ```
* **Symbol:** `[MCP] → [A]`
* **Klient → serwer:** Klient MCP → serwer zasobu
* **Co się dzieje:** Klient próbuje połączyć się z Database bez tokenu. Serwer odsyła 401 i wyzwanie OAuth. Ten Challenge to nagłówek WWW-Authenticate, który informuje klienta jaki rodzaj uwierzytelnienia jest wymagany i gdzie znaleźć instrukcje jak go uzyskać. Dane NIE są zabezpieczane kryptograficznie. Może to być coś w postaci
```WWW-Authenticate: Bearer resource_metadata="https://.../.well-known/oauth-protected-resource/database/mcp"```
czyli:
  - do kolejnego połączenia użyj Bearer token
  - a resource to adres metadanych chronionego zasobu, skąd można się dowiedzieć z jakiego serwera autoryzacji skorzystać

Ta odpowiedź jest generowane w ```_reject``` i zawiera adresy /.well-known/, np."
```GET /.well-known/oauth-authorization-server```

---

### 2. 14:18:29.157 — Odkrywanie metadanych OAuth
> ```text
> 14:18:29.157 [B] GET /.well-known/oauth-protected-resource/database/mcp → 200
> 14:18:29.213 [B] GET /.well-known/oauth-authorization-server → 200
> ```
* **Symbol:** `[B]`
* **Klient → serwer:** Klient MCP → serwery metadanych OAuth
* **Co się dzieje:** Klient odkrywa metadane chronionego zasobu, a następnie endpointy serwera autoryzacji.

---

### 3. 14:18:29.323 — Dynamiczna rejestracja klienta
> ```text
> 14:18:29.323 [C] POST /register → 201 Created
> ```
* **Symbol:** `[C]`
* **Klient → serwer:** Klient MCP → serwer autoryzacji
* **Co się dzieje:** Klient rejestruje się dynamicznie na serwerze autoryzacji.
Tutaj serwerem autoryzacji jest nasz program (FastAPI). Rejestracja polega na zapisaniu informacji o kliencie (może to być przegladarka lub np MCP Inspector) i zawiera takie rzeczy jak: nazwa klienta, jego adres callback. 
Serwer zapisuje rejestracje i odpowiada ```201 Created```. Zwraca wtedy ```client_id``` i ewentualne dodatkowe metadane. Później klient używa tego ```client_id``` w żądaniu ```GET /authorize```. 
Uwaga! Callback adres klienta to nie to samo co callback aplikacji, który jest rejestrowany w GitHub.
Dzięki wykorzystaniu ```MCPGitHubProvider``` taka rejestracja jest zapisywana w zaszyfrowanym magazynie na dysku, co pozwala przetrwać rejestracji nawet w przypadku restartu. Sesja MCP jednak nie jest tak trwała i może być konieczne jej ustanowienie na nowo po restarcie.
Stąd istotne jest znaczenie JWT_SECRET

---

### 4. 14:18:29.477 — Żądanie autoryzacji
> ```text
> 14:18:29.477 [D] GET /authorize → 302 Found
> ```
* **Symbol:** `[D]`
* **Klient → serwer:** Przeglądarka → serwer autoryzacji
* **Co się dzieje:** Rozpoczyna się autoryzacja. Serwer odpowiada przekierowaniem do następnego kroku.
W przesyłanym żądaniu przekazywane są:
  - response_type=code — klient prosi o kod autoryzacyjny, który później wymieni na token.
  - client_id — identyfikuje klienta MCP zarejestrowanego w kroku [C].
  - redirect_uri — adres callbacku klienta MCP, na który Twój serwer ma odesłać klienta po zakończeniu autoryzacji. To nie jest callback GitHuba.
  - state — losowa wartość wiążąca początek i koniec logowania; pomaga wykryć podmianę lub sfałszowanie odpowiedzi.
  - code_challenge i code_challenge_method=S256 — część PKCE. Klient później musi udowodnić, że to on rozpoczął logowanie.
  - resource — wskazuje chroniony zasób, tutaj endpoint Database.

  To żądanie jest kierowane do naszego serwera FastAPI, który jest zarówno resource serverem jak i authorization serverem. Na tym etapie nie dochodzi do kontaktu z GitHub, bo GitHub będzie uczestniczył tylko w uwierzytelnieniu użytkownika. Serwerem udzielającym uprawnień jest FastAPI i dlatego klient przychodzi z tym pytaniem tylko do niego.
---

### 5. 14:18:29.491 — Strona zgody (Consent)
> ```text
> 14:18:29.491 [E] GET /consent → 200 OK
> 14:18:32.005 [E] POST /consent → 302 Found
> ```
* **Symbol:** `[E]`
* **Klient → serwer:** Przeglądarka → serwer autoryzacji
* **Co się dzieje:** Serwer pokazuje stronę zgody. Po zatwierdzeniu zgody przekierowuje przeglądarkę dalej.

Consent to ekran zgody, który pokazuje Twój serwer autoryzacji FastAPI (a nie GitHub). W tym kroku serwer pyta użytkownika, czy zgadza się, aby zarejestrowany klient MCP kontynuował logowanie i uzyskał token do korzystania z chronionego zasobu.

[D] /authorize — klient MCP rozpoczyna autoryzację.
[E] GET /consent — Twoja aplikacja wyświetla stronę zgody.
[E] POST /consent — przeglądarka przesyła decyzję użytkownika; po akceptacji aplikacja przekierowuje dalej, do logowania GitHub.
GitHub osobno uwierzytelnia użytkownika i może zapytać o zgodę na zakres read:user.
Są więc dwie różne zgody: lokalna zgoda na autoryzację klienta MCP przez Twoją aplikację oraz zgoda GitHuba na zakres dostępu żądany przez aplikację GitHub OAuth.

Ważne: zaakceptowanie strony /consent nie nadaje samo w sobie uprawnienia DATABASES_PERM. Dostęp do Database nadal sprawdza Twoja aplikacja na podstawie users.json; dlatego użytkownik może przejść logowanie, a potem dostać 403, jeśli nie ma wymaganego uprawnienia.Jest to domyślne zachowanie FastMCP, które wymaga takiej zgody.

---

### 6. 14:19:07.727 — Callback i wymiana tokena z GitHubem
> ```text
> 14:19:07.727 [F] GET /auth/callback
> 14:19:08.079 httpx2 POST [https://github.com/login/oauth/access_token](https://github.com/login/oauth/access_token) → 200 OK
> 14:19:08.092 [G] response 302 /auth/callback
> ```
* **Symbol:** `[F] → [G]` oraz `[httpx2]`
* **Klient → serwer:** Przeglądarka → aplikacja → GitHub
* **Co się dzieje:** Przeglądarka wraca do callbacku aplikacji po logowaniu. Aplikacja wymienia kod z GitHubem na token, a następnie przekierowuje przeglądarkę z powrotem do callbacku klienta MCP.

W kroku [F] przeglądarka wraca do Twojej aplikacji pod adresem callbacku skonfigurowanym w GitHub OAuth App, np. http://127.0.0.1:8000/auth/callback. To ten callback wskazuje na Twój program, który pośredniczy w OAuth.

Po zgodzie GitHub nie przekazuje przeglądarce bezpośrednio identyfikatora ani nazwy użytkownika. Zamiast tego przekierowuje ją z tymczasowym kodem autoryzacyjnym i wartością state, mniej więcej tak:

```/auth/callback?code=...&state=...```

Przeglądarka wykonuje wtedy żądanie do Twojej aplikacji. Twój serwer sprawdza state, a następnie sam — poza przeglądarką — wymienia kod na token GitHuba. Z tokenem pobiera dane użytkownika z GitHub API, np. /user. Ten przepływ odpowiada wpisom [F], żądaniu POST https://github.com/login/oauth/access_token i późniejszemu [G].

Czyli: przeglądarka dostarcza callbackowi kod, nie token GitHuba ani dane użytkownika. Token i dane pobiera już serwer. 

W przeglądarce przychodzi kod autoryzacyjny, a Twój serwer wymienia go z GitHubem na access token. Sam token nie zawiera wprost nazwy ani ID użytkownika, więc po wpisach [F] i wymianie tokenu nie widać jeszcze pobrania jego profilu.

Precyzując:

- Authorization code z callbacku jest jednorazowy. Serwer wymienia go na token i po udanej wymianie kod nie jest już potrzebny.
- Access token GitHuba jest potrzebny Twojemu serwerowi, by pytać GitHub API o tożsamość użytkownika. Nie wysyła się go klientowi MCP.
- Po zakończeniu OAuth serwer wydaje klientowi osobny token aplikacji (Bearer). Klient używa właśnie tego tokenu w żądaniach do /database/mcp; serwer weryfikuje go i na tej podstawie ustala użytkownika oraz uprawnienia.
- Są tu zatem dwa różne access tokeny: GitHubowy — używany przez serwer do komunikacji z GitHubem, i token aplikacji — używany przez klienta MCP wobec Twojego serwera.

  W [F] przeglądarka wraca z GitHuba do callbacku Twojego serwera. Dostarcza GitHubowy authorization code.
  Twój serwer wymienia go z GitHubem na tokeny i tworzy własny, krótkotrwały authorization code dla klienta MCP.
  W [G] serwer przekierowuje przeglądarkę do callbacku klienta MCP, przekazując ten kod oraz pierwotny state.
  Klient MCP odbiera kod i wysyła go do /token — to krok [H]. Serwer sprawdza PKCE i wydaje klientowi token aplikacji.
  Dopiero potem klient wysyła żądanie do /database/mcp i korzysta tam z tego tokenu (Bearer Token)
---

### 7. 14:19:08.600 — Pobranie tokenu aplikacji
> ```text
> 14:19:08.600 [H] POST /token → 200 OK
> ```
* **Symbol:** `[H]`
* **Klient → serwer:** Klient MCP → serwer autoryzacji
* **Co się dzieje:** Klient wymienia kod autoryzacyjny na token aplikacji, którego użyje w żądaniach MCP.

Od tej pory aplikacja ma Bearer Token

```Authorization: Bearer <token-aplikacji>```

---

### 8. 14:19:08.925 — Pierwsze żądanie MCP i weryfikacja w GitHub API
> ```text
> 14:19:08.925 [MCP] POST /database/mcp
> [I] GitHub token verification started
> httpx2 GET [https://api.github.com/user](https://api.github.com/user) → 200 OK
> httpx2 GET [https://api.github.com/user/repos](https://api.github.com/user/repos) → 200 OK
> [I] GitHub token verification valid
> [J] response 200; HTTP POST — 200 OK
> ```
* **Symbol:** `[MCP] → [I] → [J]`
* **Klient → serwer:** Klient MCP → serwer zasobu → GitHub API → klient MCP
* **Co się dzieje:** Pierwsze żądanie MCP z tokenem. Aplikacja weryfikuje go przez GitHub API, po czym tworzy transport MCP i odsyła odpowiedź 200.


Dane użytkownika są pobierane dopiero przy pierwszym żądaniu do MCP:

[I] aplikacja pyta GitHub API o /user i /user/repos.
Odpowiedź /user zawiera ID i login. Kod providera zapisuje je w zweryfikowanej tożsamości tokenu.
Następnie aplikacja używa ID, by sprawdzić uprawnienia w users.json.
Czyli: po zakończeniu callbacku aplikacja ma już token GitHuba, ale z podanych logów wynika, że poznaje ID/login dopiero podczas weryfikacji [I], po otrzymaniu tokenu aplikacji i ponowieniu żądania MCP.

- Klient wysyła do /database/mcp Bearer token wydany przez Twoją aplikację.
- Twój serwer najpierw sprawdza lokalnie podpis tokenu aplikacji i jego identyfikator jti. Token musi być prawidłowy i powiązany z zapisanym stanem OAuth.
- Następnie FastMCP odnajduje przechowywany token GitHuba i weryfikuje go przez GitHub API. Stąd w logach kolejne zapytania do /user i /user/repos. Odpowiedź /user dostarcza tożsamość — m.in. GitHub ID — potrzebną aplikacji do sprawdzenia uprawnień.
- Middleware sprawdza uprawnienie użytkownika w users.json; dopiero potem przepuszcza żądanie do MCP.
- Czyli token aplikacji jest weryfikowany przez Twój serwer, ale obecny sposób działania FastMCP dodatkowo sprawdza token źródłowy u GitHuba. Kod middleware wywołuje github_auth.verify_token(...) (main.py); FastMCP deleguje tę metodę do load_access_token, które sprawdza token JWT, mapowanie jti, a następnie weryfikuje powiązany token dostawcy (proxy.py).
- Strzałka do GitHuba na diagramie opisuje dodatkową weryfikację, nie wymianę Bearer tokenu klienta z GitHubem. W tej konfiguracji nie ma włączonego cache weryfikacji GitHub tokenu, więc takie zapytania mogą pojawiać się przy każdym żądaniu MCP.

---

### 9. 14:19:09.851 — Powiadomienie MCP (202 Accepted)
> ```text
> 14:19:09.851 [MCP] POST /database/mcp
> [I] token verification valid
> [K] response 202
> HTTP POST — 202 Accepted
> ```
* **Symbol:** `[MCP] → [I] → [K]`
* **Klient → serwer:** Klient MCP → serwer zasobu → GitHub API → klient MCP
* **Co się dzieje:** Kolejny POST to powiadomienie MCP. Serwer przyjmuje je, ale nie odsyła osobnej odpowiedzi MCP — stąd 202 Accepted.

---

### 10. 14:19:11.026 — Otwarcie strumienia Streamable HTTP
> ```text
> 14:19:11.026 [MCP] GET /database/mcp
> [I] token verification valid
> [L] response 200; HTTP GET — 200 OK
> ```
* **Symbol:** `[MCP] → [I] → [L]`
* **Klient → serwer:** Klient MCP → serwer zasobu → GitHub API → klient MCP
* **Co się dzieje:** Klient otwiera strumień Streamable HTTP. Serwer potwierdza jego otwarcie kodem 200.

  „Utworzenie transportu MCP” oznacza, że serwer przygotował obsługę połączenia MCP dla klienta — nie że otworzył połączenie z bazą danych.

  W tym przebiegu pierwszy uwierzytelniony POST /database/mcp ustanowił sesję transportu Streamable HTTP. Serwer wygenerował dla niej identyfikator, którego może używać do powiązania kolejnych żądań klienta z tą sesją. To warstwa komunikacji protokołu MCP; pojawia się po autoryzacji żądania przez middleware w main.py, a transport Streamable HTTP jest skonfigurowany przy tworzeniu aplikacji Database w main.py.

  Samo utworzenie transportu nie oznacza jeszcze wywołania narzędzia ani wykonania zapytania do bazy. To raczej przygotowanie kanału, przez który klient może później wymieniać komunikaty MCP.
---

### 11. 14:19:11–14:19:13 — Dalsze równoległe żądania MCP
> ```text
> 14:19:11–14:19:13 kolejne [MCP] POST /database/mcp
> [I] kolejne poprawne weryfikacje tokenu
> [J] odpowiedzi 200
> ```
* **Symbol:** `[MCP] → [I] → [J]`
* **Klient → serwer:** Klient MCP → serwer zasobu → GitHub API → klient MCP
* **Co się dzieje:** Po zestawieniu połączenia klient wysyła dalsze żądania MCP. Otrzymuje zwykłe odpowiedzi 200. Wpisy są częściowo równoległe, więc nie da się pewnie przypisać każdego wywołania GitHub API do konkretnego żądania MCP.