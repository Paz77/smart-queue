# smart-queue

## Running the frontend

Requires Node.js 20.19+ or 22.12+ (needed by Vite 8).

```sh
cd frontend
npm install
npm run dev
```

The app will be served at http://localhost:5173.

## Running the backend

Requires Python 3.11 or newer. Macs ship with Python 3.9, so check yours first:

```sh
python3 --version
```

### First-time setup

```sh
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

On Windows, activate with `.venv\Scripts\activate` instead.

### Start the server

From `backend/`, with the virtual environment active (`source .venv/bin/activate` in each new terminal):

```sh
python -m app.main
```

- Interactive API docs: http://localhost:8000/docs
- The server restarts automatically when you save a file.
- Data is saved in `backend/queuesmart.db`, a SQLite file, so it survives restarts. The first start creates the file and loads the sample data from `app/seed.py`, including two weeks of demo visits.

### Sample accounts

| Email | Password | Role |
|---|---|---|
| jordan@queuesmart.dev | password123 | visitor |
| alex.rivera@queuesmart.dev | admin123 | admin, Northgate Student Services |
| dana.brooks@queuesmart.dev | admin123 | admin, Riverside Family Clinic |

All other visitors in `app/seed.py` also use `password123`.

### After pulling a change to the tables

If a pull changes the table classes in `app/models/` (for example, adding the `queue` table) or the sample data in `app/seed.py`, delete `backend/queuesmart.db` and restart the server. On startup the server only creates tables that are missing; it never changes ones that already exist, so an old file makes most requests fail with a 500 error. Sample data is only loaded into an empty database, so new sample data doesn't show up in an old file. The `/dev/reset` endpoint reloads the sample data but can't fix changed tables, so deleting the file is the one fix for both. Deleting the file loses nothing important: the sample data is loaded again on startup.

```sh
rm backend/queuesmart.db
```

### Run the tests

From `backend/`:

```sh
python -m pytest
```

With a coverage report:

```sh
python -m pytest --cov=app --cov-report=term-missing
```

### Settings

Optional. Set as an environment variable before starting the server.

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | `backend/queuesmart.db` | A SQLite file that keeps data between restarts. Set `sqlite://` for an in-memory database that resets every restart |
| `QUEUESMART_ENV` | `dev` | `dev` turns on the `/dev` endpoints used by the Dev Tools panel. Any other value, like `prod`, turns them off |

## Backend code (SQLModel primer)

### Where code goes

| Folder | What goes in it |
|---|---|
| `app/models/` | One file per table: the table class plus its request and response schemas |
| `app/routes/` | Endpoints only: read the request, call logic functions, commit, return the response |
| `app/logic/` | The actual work. Routes never query the database directly |

A new model file must also be imported in `app/models/__init__.py`. Tables only get created for classes Python has imported.

### Table classes and schemas

```python
from pydantic import ConfigDict
from pydantic.alias_generators import to_camel
from sqlmodel import Field, SQLModel


class Service(SQLModel, table=True):  # a table: no validation, no aliases
    id: str = Field(primary_key=True)
    expected_duration: int


class ServiceCreate(SQLModel):  # a request body
    model_config = ConfigDict(alias_generator=to_camel, validate_by_name=True, strict=True)

    expected_duration: int = Field(ge=1, le=480)


class ServicePublic(SQLModel):  # what the API returns
    model_config = ConfigDict(alias_generator=to_camel, validate_by_name=True)

    id: str
    expected_duration: int
```

- **Validation goes on schemas, not tables.** SQLModel skips validation on `table=True` classes.
- **`alias_generator=to_camel`** makes the JSON use `expectedDuration` while Python uses `expected_duration`, for both requests and responses. Validation errors also name the field `expectedDuration`. Don't put aliases on table classes.
- **`strict=True`** on request schemas rejects the wrong type instead of converting it, so `"15"` is not accepted as a number.
- **Response schemas leave out private columns.** `UserPublic` has no `password_hash`.
- Turn a table row into a response with `ServicePublic.model_validate(service)`.

### Using the database

```python
# app/logic/services.py (simplified)
def set_open(session: Session, service: Service, is_open: bool) -> None:
    queue = queue_engine.queue_for(session, service)  # open/closed lives on the service's Queue
    queue.status = "open" if is_open else "closed"
    session.add(queue)


# app/routes/services.py
@router.patch("/services/{service_id}", response_model=ServicePublic)
def update(
    service_id: str,
    body: ServiceUpdate,
    user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    service = session.get(Service, service_id)
    if service is None:
        raise ApiError(404, "not_found", "Service not found.")
    require_admin(service.organization_id, user)
    services.set_open(session, service, body.is_open)
    session.commit()
    return services.to_public(session, service)  # adds isOpen, queueLength and estimatedWait
```

- **Logic functions take `session` first and never commit.** The route commits once at the end, so a request saves everything or nothing.
- Save: `session.add(obj)`
- Fetch by id: `session.get(Service, service_id)`
- Query: `session.exec(select(Service).where(Service.organization_id == org_id)).all()`
- Delete: `session.delete(obj)`

### Errors and permissions

- Raise `ApiError(status, code, message, fields)` from `app/errors.py` for any error. It becomes `{"error": {"code", "message", "fields"}}`.
- `Depends(current_user)` gives the logged-in user, or a 401.
- `Depends(require_admin)` works when the path has `{organization_id}`. Otherwise call `require_admin(service.organization_id, user)` once you've looked up the row.

### Tests

Every test gets a fresh, seeded in-memory database. The fixtures in `tests/conftest.py`:

| Fixture | What it is |
|---|---|
| `session` | The test's database session, for setting up or checking rows |
| `client` | A logged-out client |
| `user_client` | Logged in as Jordan Lee (`u-1`), a visitor |
| `admin_client` | Logged in as Alex Rivera (`a-1`), admin of Northgate |
| `login_as("u-2")` | A client logged in as any seeded user |

The test and the client share one session, so a route that forgets to commit still looks fine in a test. To check that a route commits, call `session.rollback()` after the request, then look the row up again.
