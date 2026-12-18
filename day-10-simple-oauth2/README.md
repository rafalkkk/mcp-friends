---
title: GitHub OAuth for MCP servers
description: Configure, run, and connect the GitHub OAuth-protected FastMCP server.
ms.date: 2026-12-17
ms.topic: tutorial
keywords:
  - OAuth
  - OIDC
  - MCP
  - GitHub
estimated_reading_time: 7
---

## Cel i architektura

Aplikacja udostępnia narzędzia przez jeden serwer FastMCP działający po HTTP.
Główny punkt połączenia MCP to `http://127.0.0.1:8000/mcp`, zgodnie z
konfiguracją w [`.mcp.json`](./.mcp.json).

Serwer składa się z następujących komponentów:

* [`main.py`](./main.py) ładuje `.env`, konfiguruje `GitHubProvider`, tworzy
  główny serwer FastMCP i montuje w nim serwery narzędzi.
* [`src/database/server.py`](./src/database/server.py) udostępnia narzędzia
  `list_tables`, `describe_table` i `query_database`. SQLite jest otwierana
  tylko do odczytu.
* [`src/random_quotes/server.py`](./src/random_quotes/server.py) udostępnia
  narzędzia do przeglądania kategorii i pobierania cytatów.
* [`src/permissions.py`](./src/permissions.py) odczytuje
  [`users.json`](./users.json) i sprawdza uprawnienie wymagane przez wywoływane
  narzędzie.
* GitHub uwierzytelnia użytkownika. FastMCP obsługuje protokół OAuth oraz
  wydaje klientowi token używany do wywołań MCP.

Oba zestawy narzędzi są zamontowane w jednym serwerze MCP pod `/mcp`. Uprawnienie
zależy od wywołanego narzędzia: narzędzia bazy wymagają `DATABASES_PERM`, a
narzędzia cytatów wymagają `RANDOM_QUOTES_PERM`.

## OAuth 2.0 i OpenID Connect

OAuth 2.0 to protokół delegowania dostępu. Pozwala klientowi uzyskać token, a
następnie używać go do wywołań chronionego zasobu. Sam OAuth 2.0 nie definiuje
standardowego sposobu potwierdzania tożsamości użytkownika.

OpenID Connect (OIDC) jest warstwą tożsamości zbudowaną na OAuth 2.0. Dodaje
między innymi `ID Token`, który zawiera informacje o uwierzytelnionym
użytkowniku. Token dostępu i ID Token mają różne role: pierwszy służy do dostępu
do zasobów, drugi przekazuje klientowi informacje o tożsamości.

W tym projekcie `GitHubProvider` używa przepływu OAuth z GitHubem, aby
uwierzytelnić użytkownika i ustalić jego identyfikator. Aplikacja sprawdza
uprawnienia na podstawie identyfikatora `sub` w zweryfikowanym tokenie i pola
`github_id` w `users.json`. Kod projektu nie konfiguruje OIDC ani nie używa
ID Tokena.

Więcej informacji: [OAuth 2.0 (RFC 6749)](https://www.rfc-editor.org/rfc/rfc6749)
i [OpenID Connect Core 1.0](https://openid.net/specs/openid-connect-core-1_0.html).

## Przepływ żądania

Przy pierwszym połączeniu klient MCP nie ma jeszcze tokenu. Serwer zwraca
wyzwanie OAuth, a klient rozpoczyna logowanie. Po uzyskaniu tokenu klient
przesyła go przy wywołaniu narzędzia.

```mermaid
sequenceDiagram
    actor U as Użytkownik
    participant C as Klient MCP
    participant B as Przeglądarka
    participant A as Aplikacja FastMCP
    participant G as GitHub
    participant P as users.json
    participant D as SQLite lub dane cytatów

    C->>A: POST /mcp bez tokenu
    A-->>C: 401 + wyzwanie OAuth i adres metadanych
    C->>A: Odczyt metadanych i rejestracja klienta
    C->>B: Rozpoczęcie logowania
    B->>A: /authorize
    A-->>B: Przekierowanie do GitHub
    B->>G: Logowanie i zgoda użytkownika
    G-->>B: Przekierowanie z kodem do /auth/callback
    B->>A: /auth/callback?code=...&state=...
    A->>G: Wymiana kodu i pobranie tożsamości
    G-->>A: Token GitHub i dane użytkownika
    A-->>B: Przekierowanie do callbacku klienta
    B-->>C: Kod autoryzacyjny aplikacji
    C->>A: POST /token z kodem i dowodem PKCE
    A-->>C: Token dostępu aplikacji
    C->>A: POST /mcp z Bearer tokenem i wywołaniem narzędzia
    A->>A: Weryfikacja tokenu i wybór narzędzia
    A->>P: Sprawdzenie github_id i wymaganego uprawnienia
    P-->>A: Uprawnienie przyznane albo odmowa
    alt Wywołanie narzędzia bazy
        A->>D: Wykonanie zapytania tylko do odczytu
        D-->>A: Wynik zapytania
    else Wywołanie narzędzia cytatów
        A->>D: Odczyt kategorii lub wybór cytatu
        D-->>A: Wynik
    end
    A-->>C: Odpowiedź MCP albo błąd braku uprawnień
```

Wyzwanie `401` podczas pierwszego połączenia jest normalne. Po zalogowaniu klient
przechowuje token i używa go w kolejnych żądaniach. Użytkownik może przejść
logowanie OAuth, ale nadal otrzyma odmowę, jeśli jego konto lub wymagane
uprawnienie nie są wpisane w `users.json`.

## Wymagania

* Python 3.14 lub nowszy
* `uv`
* Klient MCP obsługujący OAuth, na przykład VS Code
* Konto GitHub i skonfigurowana aplikacja OAuth GitHub

## Utworzenie aplikacji OAuth w GitHub

1. Otwórz **GitHub → Settings → Developer settings → OAuth Apps** i wybierz
   **New OAuth App**.
2. Ustaw **Application name**, na przykład `Local Secure MCP`.
3. Ustaw **Homepage URL** na `http://127.0.0.1:8000`.
4. Ustaw **Authorization callback URL** na
   `http://127.0.0.1:8000/auth/callback`.
5. Zarejestruj aplikację. Skopiuj **Client ID** i wygeneruj **Client Secret**.

Adres callbacku w GitHub musi być taki sam jak `GITHUB_REDIRECT_URI` w `.env`.
Używaj konsekwentnie tego samego hosta, schematu i portu. Na przykład
`localhost` i `127.0.0.1` są różnymi hostami.

## Konfiguracja `.env`

Z katalogu projektu utwórz lokalny plik `.env` na podstawie
[`.env.example`](./.env.example):

```powershell
Copy-Item .env.example .env
```

Wygeneruj sekret do podpisywania tokenów:

```powershell
uv run python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Otwórz `.env` i zastąp przykładowe wartości:

```dotenv
GITHUB_CLIENT_ID=wartosc-z-GitHub
GITHUB_CLIENT_SECRET=sekret-z-GitHub
PUBLIC_BASE_URL=http://127.0.0.1:8000
GITHUB_REDIRECT_URI=http://127.0.0.1:8000/auth/callback
JWT_SECRET=wygenerowany-losowy-sekret
USERS_CONFIG_FILE=users.json
```

`JWT_SECRET` powinien mieć co najmniej 32 znaki. Nie używaj wartości
zastępczych z `.env.example` i nie zapisuj `.env` w repozytorium.

## Nadanie uprawnień użytkownikowi

Dodaj konto GitHub do `users.json`, używając jego numerycznego GitHub ID:

```json
{
  "users": [
    {
      "github_id": 12345678,
      "username": "twoj-login-github",
      "permissions": [
        "RANDOM_QUOTES_PERM",
        "DATABASES_PERM"
      ]
    }
  ]
}
```

Zastąp przykładowe ID i login danymi swojego konta. `RANDOM_QUOTES_PERM`
umożliwia używanie narzędzi cytatów, a `DATABASES_PERM` narzędzi bazy.
Dodaj tylko te uprawnienia, których użytkownik potrzebuje. Obecny kod nie
rejestruje automatycznie użytkowników.

## Uruchomienie i połączenie klienta

Z katalogu projektu zainstaluj zależności i uruchom serwer:

```powershell
uv sync --locked
uv run python main.py
```

Serwer nasłuchuje na `127.0.0.1:8000`. Skonfiguruj klienta MCP, aby łączył się
z jednym endpointem:

```json
{
  "servers": {
    "secure-mcp": {
      "type": "http",
      "url": "http://127.0.0.1:8000/mcp"
    }
  }
}
```

Przy pierwszym połączeniu zaakceptuj logowanie GitHub w otwartej przeglądarce.
Klient sam uzyska i prześle token. Nie kopiuj tokenu ani Client Secret do
konfiguracji klienta.

## Typowe problemy

### Port 8000 jest zajęty

Serwer nie może wystartować, jeśli inny proces już nasłuchuje na tym porcie. W
PowerShell sprawdź proces poleceniem
`Get-NetTCPConnection -LocalPort 8000 -State Listen`, a następnie sprawdź jego
PID poleceniem `Get-Process -Id <PID>`. Zatrzymaj właściwy proces albo zmień
port w `main.py` i zaktualizuj `PUBLIC_BASE_URL`, `GITHUB_REDIRECT_URI`,
callback URL w GitHub oraz adres w konfiguracji klienta.

### Brak wymaganej zmiennej środowiskowej

Sprawdź, czy `.env` istnieje i zawiera wszystkie wymagane wartości. `main.py`
odczytuje je podczas startu.

### Błąd `redirect_uri` lub problem z powrotem z GitHub

Sprawdź, czy callback URL w GitHub dokładnie odpowiada `GITHUB_REDIRECT_URI`,
włącznie z hostem, schematem i portem.

### HTTP 401 przy pierwszym połączeniu

To oczekiwane wyzwanie do rozpoczęcia OAuth. Upewnij się, że klient MCP obsługuje
OAuth i dokończ logowanie.

### Odmowa dostępu po zalogowaniu

Sprawdź, czy `github_id` użytkownika jest wpisany w `users.json` i czy ma
uprawnienie wymagane przez wywoływane narzędzie.

### Brak pliku `wizard_shop.db`

Umieść plik bazy w lokalizacji wyznaczonej przez `DATABASE_PATH` w
[`src/database/server.py`](./src/database/server.py).

### Klient nie może odnaleźć endpointu

Użyj adresu `http://127.0.0.1:8000/mcp`. W obecnym kodzie oba zestawy narzędzi
są zamontowane pod tym samym endpointem, a nie pod osobnymi ścieżkami.

