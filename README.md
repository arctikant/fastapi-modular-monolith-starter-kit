# FastAPI Modular Monolith Starter Kit

This project is intended to speed up the process of creating Rest API applications on the [FastAPI](https://fastapi.tiangolo.com) framework built on the Layered Architecture and Modular Monolith principles. This is not a ready-made solution, but a set of basic functions and approaches that can be easily customized and used as a foundation for a project. 

This Starter Kit was inspired by the official template from FastAPI [full-stack-fastapi-template](https://github.com/fastapi/full-stack-fastapi-template), best practices from here [fastapi-best-practices](https://github.com/zhanymkanov/fastapi-best-practices) and a lot of other resource related to this topics.

The project emphasizes the modern approaches and best practices for creation of web applications on Python and maximizes the use of asynchronous communication. All libraries that interact with external services or the file system are asynchronous.

**The Project Goals:**

- To provide a basic structure and architecture for a FastAPI application based on the principles of layering and modularity, which will allow for comfortable development, scaling and maintenance of the project in the long run.
- To provide a basic implementation for a FastAPI application of key functionalities such as DB layer, Authorization/Authentication, Events, Cache, Rate Limiter, Queue, Mails, Testing, Logging, etc., which are often required in the backend applications.

> [!WARNING]
> The implementation is not perfect and, of course, subjective. There are nuances with violation of abstraction between layers (for the sake of simplicity and convenience) and many other things that could be done differently, added or improved. If you have any ideas how to make it better, please let me know.

## General

### Database Layer

**Used:**

- Database: [PostgreSQL](https://www.postgresql.org)
- PostgreSQL adapter: [psycopg3](https://www.psycopg.org)
- ORM: [SQLAlchemy](https://www.sqlalchemy.org) 2.0+ (async)
- Migration tool: [Alembic](https://github.com/sqlalchemy/alembic)

**Key Notes:**

- `app.core.db.BaseModel` - implements general model logic. All custom models should inherit it. `BaseModel` itself inherits from `sqlalchemy.orm.DeclarativeBase`.
- `app.core.db.SoftDeleteMixin` - implements soft delete functionality. To add soft delete logic for your particular model you just need to inherit `SoftDeleteMixin`.
- `app.core.db.BaseRepository` - implements general CRUD operations (`get`, `first`, `exists`, `count`, `get_list`, `create`, `update`, `save`, `delete`) as well as paginated list retrieval (`get_paginated_list`) with sorting, filtering, and search (`search_fields` + `app.core.db.ListParams`) returning `app.core.db.PaginatedResult`. Note that `create()`, `update()`, and `save()` are synchronous stage operations, while `commit()`, `flush()`, and `delete()` are async.
- `DBSessionDep` form `app.core.deps dependency` should be used to retrieve `sqlalchemy.ext.asyncio.AsyncSession` from FastAPI DI system.
- All models must be imported in `app/core/models.py`, so Alembic will be able to see and work with them.

There is some violation of the interaction between the abstraction layers here, as `sqlalchemy.ext.asyncio.AsyncSession` is passed into services rather than being encapsulated in repositories as is often happens. This is done consciously and there are several reasons for this:

1. I'm absolutely certain that I won't change SQLAlchemy for something else. So there is no need to build a layer of abstraction around it and overcomplicate the architecture.
    
2. I am also pretty sure that my primary database will remain a SQL database. Other databases may be added, such as ElasticSearch, but they will not be a replacement for the main database.
    
3. This allows service-level transaction management, which makes it possible to combine calls to multiple methods of different repositories within a single transaction. For example:
    
    ```python
    async def delete(self, user_id: int | None = None, user: User | None = None) -> None:
        ...
        await self._token_repository.delete_by_user_id(user_id)
        await self._user_repository.delete(model_id=user_id, model=user)
        await self._user_repository.commit()
        ...
    ```
    

### API Layer

**Used:**

- Rate limiting tool: [fastapi-limiter](https://github.com/long2ice/fastapi-limiter)
- Storage provider: [Redis](https://redis.io)

**Key Notes:**

- `APIRouter` from `fastapi` should be used to group related routes together. They should be placed into separate files located in `routes.v<api-version>` of your modules. For example: `app.account.routes.v1.users.py` .
    
- Each module has a top level router, which combines all group routers in one main router. For example: `app.account.routers.py` .
    
- Top level router from each module should be registered in the app router in `app.core.routers.py` with its module prefix (for example, `router_v1.include_router(account_router_v1, prefix='/account')`).
    
- `app.core.api.ListParamsBuilder` - dependency, that parses and builds the list request parameters (sorting, filtering, pagination, and trimmed `search` query string). It uses `app.core.db.ListParams`, `app.core.db.SortParam` , `app.core.db.FilterParam` Pydantic models. So we can extend them and customize validation rules. For example in `app.account.schemas.user.py`:
    
    ```python
    from app.core.db import FilterParam, ListParams, SortParam
    
    class UserSortParam(SortParam):
        field: Literal['id', 'username', 'status_id', 'created_at']
    
    class UserFilterParam(FilterParam):
        field: Literal['id', 'username', 'status_id']
    
    class UserListParams(ListParams):
        sort: list[UserSortParam] | None = Field(None, description='Sorting parameters')
        filters: list[UserFilterParam] | None = Field(None, description='Filtering parameters')
    ```
    
    Then we create instance of `app.core.api.ListParamsBuilder` and use it in path operation function:
    
    ```python
    from app.account.schemas.user import UserFilterParam, UserListParams, UserResponse, UserSortParam
    from app.core.api import ListParamsBuilder, PaginatedResponse
    
    list_params_builder = ListParamsBuilder(UserListParams, UserSortParam, UserFilterParam)
    
    @router.get('')
    async def get_list(request: UserListParams = Depends(list_params_builder)
    ) -> PaginatedResponse[list[UserResponse]]:
        ...
    ```
    
- `app.core.api.ConfigurableRateLimiter` - it is just a simple wrapper for `RateLimiter` dependency from `fastapi_limiter` package, that adds the ability to enable/disable limiting from config.
    
    Here is how limiter can be used `APIRouter` :
    
    ```python
    from app.core.api import ConfigurableRateLimiter
    
    router = APIRouter(dependencies=[Depends(ConfigurableRateLimiter(times=3, seconds=60))])
    ```
    
    Pretty the same for pass operation function:
    
    ```python
    from app.core.api import ConfigurableRateLimiter
    
    @app.get("/", dependencies=[Depends(ConfigurableRateLimiter(times=3, seconds=60))])
    async def index():
        ...
    ```
    
    And thanks to configurable nature, in `.test.env` you can set `RATE_LIMITER_ENABLED=False` , that will disable the limiter for testing environment.

- `app.core.api` also provides shared API exceptions (`GeneralException`, `InvalidInput`, `NotFoundException`, `NotAuthorizedException`, `RateLimitExceededException`) and `ErrorKey` with optional `error_key`, `error_params`, and HTTP `headers` support, handled uniformly by `app.core.exception_handlers.ExceptionHandlers`.
    

### Config

**Key Notes:**
- Application configurations can be obtained via `app.core.configs.app_config`.
- Each module should have its own `config.py` (if necessary), which should be inherited from the `app.core.configs.BaseConfig`.
- All configs retrieve the parameters from the `.env` file.
- `.test.env` - overrides the configuration parameters for the `testing` environment.
- `.sample.env` - is just a sample describing all the parameters that are used. It should be copied into `.env` on the first deploy of our application.

### Dependency Injection.

Usage of external DI containers like [python-dependency-injector](https://github.com/ets-labs/python-dependency-injector) can make some of the solutions in this code more elegant and greatly improve portability of the code to other frameworks, but for simplicity and consistency I've decided to stick with built-in FastAPI DI capabilities for now.

### Policies. Action access logic.

**Key Notes:**

- All policy files should be placed in the `policies` directory in our module.

I found it really useful to separate action access logic and action logic itself. This approach works great on medium to large size projects and makes it much easier to support them over the long term. We don't need to install any third-party library to implement this. I don’t have a place for this logic in the Starter Kit at the moment, so I will just show you an example. It's quite simple.

In your `app.our_module.policies.users.py` :

```python
from app.account import ActiveUser
from app.account.exceptions import ActionNotAllowed

async def can_update(user: ActiveUser) -> bool:
    # Any logic we need to restrict access to this action.
    if not user.is_admin:
        raise ActionNotAllowed("You don't have permission to update the user")
    
    return True
```

Then we can use it in our path operation function:

```python
@router.patch('/{user_id}', dependencies=[Depends(can_update)])
async def update(user_id: int) -> None:
    ...
```

As you can see, the FastAPI DI system allows us to easily and quite elegantly add these checks to our routes. Also we can use it anywhere in our code, for example in your services. We just have to pass the necessary parameters in our function:

```python
from app.account.exceptions import ActionNotAllowed

async def update_status(user_id: int, status_id: UserStatus) -> User:
    user = await self.get(user_id)

    if not await can_update(user):
        raise ActionNotAllowed("You don't have permission to update the user.")
```

This approach allows us to keep our action access logic in a single place and reuse it if needed. Also it better aligns with SRP from SOLID.

### Gateways. Sync cross-module communication.

**Key Notes:**

- Gateways should be placed into `gateway.py` of each module.

It would be great to create a single entry point for all external sync calls to our module. I suggest we call it Gateway. If we need to call some actions from our module, we should do it through the Gateway. So, first, we create interface which we will use in our dependency and show everyone outside the module:

```python
from app.account.schemas.user import UserDTO
from app.core.db import ListParams, PaginatedResult

class AccountGatewayInterface(ABC):
    @abstractmethod
    async def get_user(self, user_id: int) -> UserDTO | None:
        """
        Returns User model by given user_id.
        """
        raise NotImplementedError

    @abstractmethod
    async def get_user_list(self, params: ListParams) -> PaginatedResult[UserDTO]:
        """
        Returns PaginatedResult with a list of User models. ListParams input parameter can be used
        to pass pagination, sort and filter parameters
        """
        raise NotImplementedError
```

Next, we have to implement it:

```python
from app.account.services.user import UserService

class AccountGateway(AccountGatewayInterface):
    def __init__(self, user_service: UserService) -> None:
        self._user_service = user_service

    async def get_user(self, user_id: int) -> UserDTO | None:
        user = await self._user_service.get(user_id)

        return UserDTO(**user.to_dict()) if user else None

    async def get_user_list(self, params: ListParams) -> PaginatedResult[UserDTO]:
        return await self._user_service.get_list(params, UserDTO)
```

We can use our dependencies here, because it will be a dependency itself and the FastAPI DI system will resolve everything for us.

Then, we can create function that will be responsible for creating an instance of our `AccountGateway` and define the dependency:

```python
from app.account.gateway import AccountGateway as AccountGatewayClass
from app.account.gateway import AccountGatewayInterface
from app.account.services.user import UserService as UserServiceClass

async def get_gateway(user_service: Annotated[UserServiceClass, Depends(get_user_service)]) -> AccountGatewayInterface:
    return AccountGatewayClass(user_service=user_service)
    
AccountGateway = Annotated[AccountGatewayInterface, Depends(get_gateway)]
```

In `__init__.py` of any module we explicitly define what we want to expose from it.

```python
from app.account.dependencies.services import ActiveUser, AccountGateway, CurrentUser
from app.account.events import UserCreated, UserDeleted
from app.account.schemas.user import UserDTO
from app.account.routers import router_v1

__all__ = [
    'router_v1',
    'CurrentUser',
    'ActiveUser',
    'AccountGateway',
    'UserDTO',
    'UserCreated',
    'UserDeleted'
]
```

And finally in any other module we can retrieve it from FastAPI DI system and make a call:

```python
from app.account import AccountGateway

@router.get('/comments/{comment_id}')
async def get(account_gateway: AccountGateway) -> Response:
    ...
    user = await account_gateway.get_user(user_id)
    ...
```

In such a project structure, the module should expose only dependencies, entity DTOs, events and routers. It would be a more clear approach if we could expose only `AccountGateway` dependency to keep all external logic of our module in one place, but I want to leverage the power of the FastAPI DI system, so I also expose `ActiveUser` and `CurrentUser` dependencies. But we will still do all external call to our module through one entry point - our Gateway.

My preference is not to maximize the level of abstraction wherever we can, but to strike a healthy balance between the level of abstraction and simplicity. The main thing is that the chosen approach should meet our specific needs for the project and allow us to easily refactor and scale our code in the long run.

Another interesting thing that Gateway allows us to do is that if we decide to take our module to a separate microservice in the future, we only need to implement a new version of Gateway that will make HTTP requests to the external microservice. Pretty the same we will have to do with `CurrentUser`, `ActiveUser` and events. We are exposing here only `UserDTO`, not the users model, so we don't have to change too much here, just pack response into `UserDTO` and return. Meanwhile, other modules interacting with our module will feel no difference and continue to work as before.

## Services

### Events service. Async cross-module communication.

**Used:**

- Event dispatching/handling: [fastapi-events](https://github.com/melvinkcx/fastapi-events)

**Key Notes:**

- All Events should be placed into `events.py` and Listeners into `listeners.py` of each module.
- `@listener` decorator from `app.core.deps` should be used to define the event listener.
- All `listeners.py` from our modules should be imported in `app.core.listeners.py` .This will make listeners work properly.
- `EventsService` dependency from `app.core.deps` should be used to retrieve an instance that implements `app.core.services.events.EventsServiceInterface` from FastAPI DI system.
- To create Event we have to create child class from `app.core.services.events.BaseEvent` and define our event’s fields. `BaseEvent` just inherit Pydantic `BaseModel`, so probably you already know how to deal with it.

Events Service built on top of the `fastapi-events`. This library is the closest in interface to what I wanted to get, so I'll stick with it. But you can implement another provider if you need it.

This is implementation of the async event-driven communication between our modules. We have Events and Listeners. We can dispatch Events from one module and execute any business logic in response to this event (our Listeners) from any modules of our application completely independently. This is probably the best level of abstraction between modules, which is very cool in theory, but it is very difficult to use only this approach in real-world application.

This approach will also allow us to transition relatively easily to using message brokers like RabbitMQ, Redis or Kafka if we decide to make our module a separate microservice in the future.

Event can look like this:

```python
class UserCreated(BaseEvent):
    __event_name__ = 'user_created'

    id: int
    email: EmailStr
    username: str
```

To create Listener we should utilize the `@listener` decorator and pass the Event class we want to listen to:

```python
@listener(UserCreated)
async def user_created_listener(event: ListenedEvent) -> None:
    print(event)
```

As a parameter in a Listener `app.core.services.events.ListenedEvent` object will be passed. It’s just simple `dataclass` with event name and data fields:

```python
@dataclass
class ListenedEvent:
    name: str
    data: Any
```

To dispatch the Event we should use `EventsService` :

```python
from app.core.deps import EventsServiceDep

@router.get('/')
async def index(events_service: EventsServiceDep) -> Response:
    ...
    events_service.dispatch(UserCreated(**user.to_dict()))
    ...
```

### Cache service

**Used:**

- Async caching tool: [aiocache](https://github.com/aio-libs/aiocache)
- Storage provider: [Redis](https://redis.io)

**Key Notes:**

- `@cached` decorator from `app.core.deps` should be used to add caching for path operation function.
- `CacheService` dependency from `app.core.deps` should be used to retrieve an instance that implements `app.core.services.cache.CacheServiceInterface` from FastAPI DI system.

This is just typical cache service that provides a convenient way to cache path operation functions:

```python
from app.core.deps import cached

@app.get("/items/{item_id}")
@cached(ttl=60, key_builder=lambda f, *args, **kwargs: f"item:{kwargs['item_id']}")
async def get(item_id: int):
    ...
```

As well as any arbitrary data:

```python
from app.core.deps import CacheServiceDep

@router.get('/')
async def index(cache_service: CacheServiceDep) -> Response:
    ...
    cache_service.set(key='key', value='value', ttl=60)
    ...
    cache_service.get('key')
    ...
    cache_service.delete('key')
```

### Queue service

**Used:**

- Async distributed task manager: [Taskiq](https://taskiq-python.github.io)
- Taskiq Redis broker: [Taskiq-Redis](https://github.com/taskiq-python/taskiq-redis)
- Message broker: [Redis](https://redis.io)

**Key Notes:**

- `@queued` decorator from `app.core.deps` should be used to define the queue task.
- Each queue task should be inherited from `app.core.services.queue.BaseTask`, has a `__task_name__` attribute and implements `run(...)` method.
- Periodic/scheduled tasks can define `__schedule__: ClassVar[list[dict[str, Any]]] = [{'cron': '...'}]` on a `BaseTask` subclass; `queue_scheduler` (`TaskiqScheduler` with `LabelScheduleSource`) picks up and triggers them automatically.
- `QueueService` dependency from `app.core.deps` should be used to retrieve an instance that implements `app.core.services.queue.QueueServiceInterface` from FastAPI DI system.
- All module tasks should be placed into `tasks.py` in our module. Then we should import `tasks.py` from our modules into `app.core.tasks.py` to make them visible for queue workers and the scheduler.

Here is how queue tasks might look like:

```python
from app.core.deps import queued
from app.core.services.queue import BaseTask

@queued
class SendEmail(BaseTask):
    __task_name__ = 'mail.send'

    async def run(self, content: str, email_data: dict) -> None:
        ...
        message = EmailMessage()  
        ... 
  
        await aiosmtplib.send(message, **smtp_config)
```

To send it to the queue we should use `QueueService`:

```python
from app.core.deps import QueueServiceDep

@router.get('/')
async def index(queue_service: QueueServiceDep) -> Response:
    ...
    await queue_service.push(
        task=SendEmail,  
        data={'content': template.render(), 'email_data': email_data},
    )
```

### Background jobs

**Used:**

- Persistent job tracking table: `core_jobs` (`app.core.jobs.models.Job`)
- JSONB metadata updates and active-job queries: `JobRepository`

**Key Notes:**

- `app.core.jobs` provides DB-backed tracking for asynchronous background tasks enqueued via `QueueService`.
- `JobStatus` (`PENDING`, `RUNNING`, `COMPLETED`, `FAILED`, `CANCELLED`) and the project's `JobType` enum live in `app/core/jobs/enums.py`. Register application job types in `JobType` (or any custom `IntEnum`).
- `JobService` is injected into routes/services via `JobServiceDep` (from `app.core.jobs.deps`), or constructed inside background workers via `build_job_service(session)` with an `AsyncSession`.
- `job_service.start_job(...)` creates a `PENDING` job record and pushes the `BaseTask` onto `QueueService` with `job_id`, marking the job `FAILED` with `JobErrorKey.ENQUEUE_FAILED` if enqueueing fails.
- Workers update state using lifecycle helpers: `mark_running`, `update_progress`, `mark_completed`, `mark_failed` (accepting `JobErrorKey`, any `StrEnum`, or `str` plus optional `error_params`), and `mark_cancelled` (atomically merging JSONB `meta` patches).
- Clients can poll job status and metadata via **GET** `/api/v1/jobs/{external_id}` (scoped to the authenticated user).

### File uploads

**Used:**

- Persistent file metadata table: `core_files` (`app.core.files.models.StorageFile`)
- Direct-to-object-storage presigned upload flow: `FileService`
- Scheduled cleanup task: `CleanupExpiredFilesTask` (`app.core.files.tasks`)

**Key Notes:**

- `app.core.files` coordinates DB records in `core_files` with object storage operations via `StorageServiceInterface`.
- `FileStatus` (`INIT`, `SUCCESS`) and `FileType` live in `app/core/files/enums.py`. Register application-specific file types in `FileType` (or any custom `IntEnum`).
- Define upload validation rules (bucket attribute, key prefix, allowed extensions/MIME types, max size, TTL, and optional async `pre_sign_guard`) using `UploadPolicy` and register them at module startup via `register_upload_policy(...)` from `app.core.files`.
- `FileService` is injected into routes/services via `FileServiceDep` (from `app.core.files.deps`), or constructed inside background workers via `build_file_service(session)`.
- Clients request a presigned PUT URL via **POST** `/api/v1/storage/upload-url`, upload directly to S3/RustFS, and finalize via **POST** `/api/v1/storage/files/{external_id}/finish` (which verifies ownership, expiration, and object existence/size via `head_object`).
- `FileService.create_download_url(...)`, `get_content(...)`, and `delete(...)` handle private presigned downloads, byte reads, and coordinated DB + object deletion.
- `CleanupExpiredFilesTask` runs daily at 03:00 UTC (`{'cron': '0 3 * * *'}`) via `queue_scheduler` to purge expired files and stale `INIT` records (older than 24 hours).

### Mail service

**Used:**

- Async email handling: [aiosmtplib](https://aiosmtplib.readthedocs.io/en/stable)
- Test SMTP server: [MailHog](https://github.com/mailhog/MailHog)
- Template engine: [Jinja2](https://jinja.palletsprojects.com)

**Key Notes:**

- `MailService` dependency from `app.core.deps` should be used to retrieve an instance that implements `app.core.services.mail.MailServiceInterface` from FastAPI DI system.
- Each email template should inherit `app.core.services.mail.BaseTemplate` and implement `_get_dir(...)` and `_get_name(...)` methods.
- All email template classes should be placed into `emails.templates.py` in each module. Actual HTML templates should be placed in the `emails.views` directory.
- Mail sending operation can be executed in the background using `QueueService`.

An email template class example:

```python
from app.core.services.mail import BaseTemplate

class UserRegistration(BaseTemplate):
    def __init__(self, username: str, project_name: str, link: str):
        self.username = username
        self.project_name = project_name
        self.link = link
        
    def _get_dir(self) -> Path:
        return Path('app/account/emails/views')

    def _get_name(self) -> str:
        return 'user_registration.html'
```

And HTML template `user_registration.html`:

```html
<h1> Hello {{ username }}!</h1>

<p>You have successfully registered on <b>{{ project_name }}</b>.</p>
<p>To finish registration process, please follow this link: <a href="{{ link }}">Finish Registration</a></p>
<p>Thank you and welcome to your new account!</p>
```

To send an email we should use `MailService`:

```python
from app.core.services.mail import EmailData
from app.core.deps import MailServiceDep

@router.get('/')
async def index(mail_service: MailServiceDep) -> Response:
    ...
    email_data = EmailData(subject='Successful registration', recipient=user.email)
    template = UserRegistration(username=user.username, project_name=app_config.PROJECT_NAME, link=link)
    await mail_service.send(template=template, email_data=email_data)
    
    # Or to send on background using QueueService
    await mail_service.queue(template=template, email_data=email_data)
```

### Logging service

**Used:**

- Logging solution: [structlog](https://www.structlog.org/en/stable)

**Key Notes:**

- We can customize structlog configuration in `app/core/config/structlog.py` .
- `logger` instance is designed as a Singleton that implements `app.core.services.log.LogServiceInterface` and can be found in `app.core.deps.py`.
- Both sync and async methods can be used.

The `logger` can be used in this way:

```python
from app.core.deps import logger

await logger.a_info('Something happened')
```

### Storage service

**Used:**

- Async S3 client: [aioboto3](https://aioboto3.readthedocs.io)
- Local S3-compatible object storage: [RustFS](https://rustfs.com) (`rustfs` + `rustfs_init` in `docker-compose.yaml`)

**Key Notes:**

- `StorageServiceDep` from `app.core.deps` (or `get_storage_service()` from `app.core.services.storage`) provides an implementation of `StorageServiceInterface`.
- `StorageServiceInterface` exposes `generate_presigned_put_url`, `generate_presigned_get_url` (with optional attachment filename sanitization), `head_object`, `put_object`, `get_object_bytes`, and `delete_object`.
- `S3StorageService` separates `S3_ENDPOINT_URL` (used for internal server-to-S3 operations like `head_object`, `put_object`, `get_object_bytes`, `delete_object`) from `S3_PUBLIC_ENDPOINT_URL` (used to sign presigned URLs returned to clients), and supports configurable `S3_ADDRESSING_STYLE` (`path`, `virtual`, or `auto`).
- On `docker compose up`, `rustfs_init` ensures `S3_TEMP_BUCKET` (`temp-upload`, with a 1-day expiration lifecycle rule) and `S3_MAIN_BUCKET` (`main-storage`) exist.

## Modules

### **Account** (**Authorization**/**Authentication**) module.

**Used:**

- JWT manipulations: [PyJWT](https://pyjwt.readthedocs.io/en/stable)
- Hashing: [PassLib](https://passlib.readthedocs.io/en/stable)

**Key Notes**:

- Login endpoint:
    - **POST** `/account/auth/login`.
- Registration & email verification endpoints:
    - **POST** `/account/auth/register`.
    - **GET** `/account/auth/verify-email`
    - **POST** `/account/auth/resend-verification-email`
- Tokens refreshing endpoint:
    - **POST** `/account/auth/refresh-token`.
- Password restoration endpoints:
    - **POST** `/account/auth/restore-password`
    - **POST** `/account/auth/reset-password`
- Users CRUD endpoints:
    - **GET** `/account/users?sort=id:desc,username:asc&page=1&per_page=3&filters=id:[1,2]`
    - **GET** `/account/users/2`
- Profile CRUD & verification endpoints:
    - **GET** `/account/profile`
    - **PATCH** `/account/profile` (supports username, email change via pending verification, `cancel_pending_email`, and password change verified with `current_password`)
    - **POST** `/account/profile/resend-verification`
    - **DEL** `/account/profile`
- Dependencies `CurrentUser` and `ActiveUser` should be used for retrieving current user by access_token in headers in path operation function.
- Gateway dependency `AccountGateway` provides centralized access to the module functions.
- Module provides basic events `UserCreated`, `UserDeleted` on which any module can subscribe.

Account module implements basic authorization/authentication, email verification, and profile management logic based on JWT access tokens and DB-backed tokens. It is located in the `app.account` directory. In `app.account.__init__.py` we can find what is explicitly exposed from the module and what can be used to communicate with it.

- **Email verification on signup:** newly registered users start with `UserStatus.NOT_VERIFIED` and confirm their address via `GET /account/auth/verify-email`, which redirects to `FRONTEND_VERIFY_EMAIL_SUCCESS_URL` or `FRONTEND_VERIFY_EMAIL_FAILURE_URL`. Verification lifetime and resend cooldown are controlled by `VERIFICATION_TOKEN_EXPIRE_HOURS` and `VERIFICATION_TOKEN_RATE_MINUTES`.
- **Profile updates & email changes:** updating `email` stores the requested address in `pending_email` and sends a confirmation link until verified (can be cancelled with `cancel_pending_email=True` or resent via `POST /account/profile/resend-verification`); changing `password` requires `current_password` verification.
- **Unified DB-backed tokens:** `account_tokens` stores hashed refresh, email verification, and password reset tokens (indexed by 24-character token prefix and `type_id`, verified against the full token hash).

## Development Environment and Tooling

### Package manager and deployment

**Used:**

- Package manager: [uv](https://docs.astral.sh/uv)
- Development environment: [Docker](https://www.docker.com) and [Docker Compose](https://docs.docker.com/compose)

> [!WARNING]
> This environment is designed for convenient local development and is not optimized for production. Please do not use these `docker-compose.yaml` and `Dockerfile` on your production servers.

**Getting started**

1. Install Docker and Docker Compose.
2. Copy `.sample.env` into `.env` and update configuration parameters.
3. Build app image `docker compose build`
4. Run server `docker compose up -d`

**Check the app logs**
- `docker compose logs web`

**Install dependencies locally**
- `uv sync --extra dev`

**Create Alembic migrations locally**

- `docker compose exec web alembic upgrade head` - to upgrade to the latest migration
- `docker compose exec web alembic downgrade -1` - to revert latest migration
- `docker compose exec web alembic revision --autogenerate -m "create some table."`  - to create a new migration

### Static code analyzers, linters and formatters

**Used:**

- Linter and code formatter: [Ruff](https://docs.astral.sh/ruff)
- Type checker: [ty](https://docs.astral.sh/ty)

**Key Notes:**
- `Ruff` helps to follow the best code style practices, while `ty` ensures that all types are used properly.
- We can customize configuration for `Ruff` and `ty` in `pyproject.toml`

**Ruff**

- `ruff check .` to check without fix
- `ruff check --fix .` to check and fix
- `ruff format .` to format

**ty**

- `ty check` to check typing

### Testing

**Used:**

- Test framework: [pytest](https://docs.pytest.org/en/stable)
- Environment management: [pytest-dotenv](https://pypi.org/project/pytest-dotenv)
- AsyncIO support: [pytest-asyncio](https://pypi.org/project/pytest-asyncio)
- Fake data generator: [Faker](https://faker.readthedocs.io/en/master)
- Factories: [Factory Boy](https://factoryboy.readthedocs.io/en/stable)
- Datetime mocking: [freezegun](https://github.com/spulec/freezegun)
- Data validation: [Cerberus](https://docs.python-cerberus.org)
- Tests coverage: [Coverage.py](https://coverage.readthedocs.io/en/7.6.1)
- Async HTTP client: [HTTPX](https://www.python-httpx.org/)

**Key Notes:**

- `.test.env` is used to override main environment parameters from `.env` for testing environment.
- All database tables are created once before all tests and dropped once after all tests accordingly to speed up test execution, so you have to handle cleaning for tables that you need in `db` fixture in `tests/conftest.py`.
- To login users in your integration tests `tests.utils.login_user` helper can be used.
- All factories must inherit `tests.factories.async_alchemy_factory.AsyncSQLAlchemyModelFactory` This class extends `factory.alchemy.SQLAlchemyModelFactory` and adds the support for async database sessions.
-  We can customize configuration for `pytest` in `pyproject.toml`

**pytest**

- `docker compose exec web pytest` to run all tests.
- `docker compose exec web pytest -v -s` to run tests with extended info and stdout.
- `docker compose exec web pytest tests/account/unit/repositories/test_user.py` to run tests from specific file.

**Coverage**

- `docker compose exec web coverage run -m pytest` to run tests with coverage.
- `docker compose exec web coverage report` to generate coverage report.
- `docker compose exec web coverage html` to generate more detailed HTML report.