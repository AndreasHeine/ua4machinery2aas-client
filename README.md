# OPC for Machinery to AAS Client

What this program does (in simple terms):
- It connects to a machine's OPC UA server.
- It listens for specific machine/job events.
- When a matching event arrives, it extracts relevant job information.
- It sends that information to create/update an Asset Administration Shell (AAS)
    representation via the BaSyx APIs.

Why this is useful:
- OPC UA is used by machines to expose data and events.
- AAS is a standardized digital representation of an asset (for example, a machine
    or a job) so IT systems can consume it consistently.
- This script acts as a translator/bridge: machine events in, AAS updates out.

## Basyx

![Basyx-AAS](img/basyx-aas.png)

## OPC UA Event Subscription Flow

In `main.py`, the client currently performs the following steps to find and process relevant events:

1. Connect to the OPC UA server using `UA_ENDPOINT_URL` and `UA_REQUEST_TIMEOUT`.
2. Load type definitions (`load_data_type_definitions`, `load_type_definitions`) and read the namespace array (`get_namespace_array`).
3. Resolve namespace indices from the namespace array for
	- `http://opcfoundation.org/UA/Machinery/`
	- `http://opcfoundation.org/UA/Machinery/Jobs/`
4. Enter via the configured machine instance `UA_MACHINE_INSTANCE_NODEID` (normalized using the helper `make_nodeid_string(...)`).
5. Navigate the address space:
	- `Machine -> MachineryBuildingBlocks -> JobManagement -> JobOrderResults`
6. Read `GeneratesEvent` references from `JobOrderResults`.
7. Use the first reference as expected event type (`event_type_nodeid`) and resolve the event type node.
8. Create a subscription with `UA_PUBLISHING_INTERVAL`.
9. Subscribe with a server-side filter via `subscribe_events(...)`:
	- `sourcenode=job_order_results_node`
	- `evtypes=[found_eventtype_node]`
	- `where_clause_generation=True`
10. Process events continuously via queue:
	- `SubscriptionHandler` puts incoming events into a bounded `asyncio.Queue` (`EVENT_QUEUE_MAXSIZE`); when the queue is
	full, the oldest event is dropped and the total number of dropped events is reported.
	- The queue is drained by `_run_event_loop(...)`, which uses `asyncio.wait_for(...)`. A failing event is logged and
	skipped instead of ending the process.
	- `process_event(...)` only processes events whose `EventType` matches the previously determined event type.
	- The event field dictionary is forwarded to `create_aas_for_job(...)` (mapping into AAS payloads happens in
	`ua_job_aas.py`), together with the one shared `AsyncBaSyxClient` instance of the process.
	- SIGINT/SIGTERM (where the event loop supports signal handlers) stop the loop; afterwards the OPC UA client and
	the BaSyx client are closed.

Event filtering is already done server-side in the subscription; client-side `EventType` checking remains as an additional safeguard.

## Features

- OPC UA connectivity via `asyncua`
- Event subscription
- AAS and submodel creation/update via BaSyx REST APIs
- Bounded event queue (back pressure) plus bounded retries with exponential backoff for BaSyx registration
- Fully configurable via environment variables

## Requirements

- Python 3.13 (used by the Docker image, the GitHub workflows and the recommended local virtual environment)
- Docker + Docker Compose (for local BaSyx backend)

Runtime dependencies are pinned in `requirements.txt`, development and test tooling in `requirements-dev.txt`:

```bash
python -m venv env
env\Scripts\activate                      # Windows (Linux/macOS: source env/bin/activate)
pip install -r requirements-dev.txt       # installs requirements.txt as well
```

## Quickstart

### 1) Start BaSyx backend (local)

```bash
cd backend
docker compose up -d
```

The following services are available by default:

- AAS Environment: http://localhost:8081
- AAS Registry: http://localhost:8082
- Submodel Registry: http://localhost:8083
- AAS Discovery: http://localhost:8084
- Dashboard API: http://localhost:8085
- AAS Web UI: http://localhost:3000


### 2) Start client via Docker image (GHCR)

The client image is available at:

`ghcr.io/andreasheine/ua4machinery2aas-client:main`

Run with the provided compose file:

```bash
docker compose up -d
```

or directly:

```bash
docker run --rm \
	--add-host=host.docker.internal:host-gateway \
	-e AAS_ENV_REPO_PATH=http://host.docker.internal:8081/shells \
	-e SUBMODEL_ENV_REPO_PATH=http://host.docker.internal:8081/submodels \
	-e AAS_REQUEST_TIMEOUT=10 \
	-e BASYX_MAX_ATTEMPTS=3 \
	-e UA_ENDPOINT_URL=opc.tcp://opcua.umati.app:4843 \
	-e UA_REQUEST_TIMEOUT=4 \
	-e UA_MACHINE_INSTANCE_NODEID=nsu=http://MyControledMachine-Namespace/UA;s=MyControledMachine \
	-e UA_PUBLISHING_INTERVAL=1000 \
	-e EVENT_QUEUE_MAXSIZE=100 \
	ghcr.io/andreasheine/ua4machinery2aas-client:main
```

## Configuration (ENV)

All parameters in `config.py` can be overridden via environment variables.

Note: The defaults below are the values from `config.py` (local Python run). In container runs via root `docker-compose.yml`, defaults are set to `http://host.docker.internal:...` so the container can reach services on the host.

### AAS/BaSyx

| Variable | Default | Note |
|---|---|---|
| `AAS_ENV_REPO_PATH` | `http://localhost:8081/shells` | AAS repository endpoint |
| `SUBMODEL_ENV_REPO_PATH` | `http://localhost:8081/submodels` | Submodel repository endpoint |
| `AAS_REQUEST_TIMEOUT` | `10` | Seconds per BaSyx HTTP request |
| `BASYX_MAX_ATTEMPTS` | `3` | Attempts per AAS/Submodel registration (at least 1) |
| `BASYX_RETRY_BASE_DELAY` | `1` | Seconds, base of the exponential backoff (5xx and connection errors) |

Registration retries cover transport errors and `5xx` responses. `4xx` responses are reported once including the
response body, because a validation error does not fix itself on a retry.

### OPC UA

| Variable | Default | Note |
|---|---|---|
| `UA_ENDPOINT_URL` | `opc.tcp://opcua.umati.app:4843` | OPC UA server endpoint |
| `UA_REQUEST_TIMEOUT` | `4` | Seconds (int) |
| `UA_USERNAME` | empty | Optional OPC UA username; requires `UA_PASSWORD` and encrypted security |
| `UA_PASSWORD` | empty | OPC UA password; supply via environment, not source control |
| `UA_SECURITY_MODE` | `None` | `None` or `SignAndEncrypt` using `Basic256Sha256` |
| `UA_CLIENT_CERT_DIR` | `pki` | Directory for the generated client certificate and private key (Compose uses `/app/pki`) |
| `UA_MACHINE_INSTANCE_NODEID` | `nsu=http://MyControledMachine-Namespace/UA;s=MyControledMachine` | NodeId of the machine instance |
| `UA_PUBLISHING_INTERVAL` | `1000` | Milliseconds (int, at least 10). Also the idle cadence of the event loop |
| `UA_CONNECT_MAX_ATTEMPTS` | `0` | Initial connect attempts; `0` keeps retrying until the server answers |
| `UA_CONNECT_RETRY_BASE_DELAY` | `1` | Seconds, base of the connect backoff |
| `UA_RECONNECT_MAX_DELAY` | `5` | Seconds, upper bound of the connect/reconnect backoff |
| `EVENT_QUEUE_MAXSIZE` | `100` | Events kept in the queue before the oldest one is dropped |

Numeric variables are validated: an unparsable value is reported and the default is used instead of failing the start.

For username/password authentication, set `UA_USERNAME`, `UA_PASSWORD`, and
`UA_SECURITY_MODE=SignAndEncrypt`. Credentials are rejected if encryption is disabled.
The client creates a persistent self-signed application certificate with URI and hostname
subject alternative names in `UA_CLIENT_CERT_DIR`; trust the generated `client_cert.der`
on the server if required. Protect `client_key.pem` and the certificate directory with
appropriate filesystem permissions, especially on Windows. The Compose volume preserves
the certificate across container restarts. If either file is missing or the pair is
invalid, startup fails instead of silently replacing the client identity.

**Security limitation:** the server certificate is obtained from endpoint discovery and
is not independently verified. Encryption alone does not prevent server impersonation;
use this mode only on a trusted network until server-certificate trust is configured.
Do not put real passwords in Compose files, source control, or command-line arguments.

## Troubleshooting

- **HTTP 4xx/5xx during AAS/submodel registration:** Check whether `backend/docker-compose.yml` is running and the
	`*_REPO_PATH` URLs are correct. For `4xx` responses the response body is printed, which shows what BaSyx rejected.
- **`registration for id: ... failed after N attempts`:** BaSyx was unreachable or returned `5xx`; the attempts are
	bounded by `BASYX_MAX_ATTEMPTS` and the event processing continues with the next event.
- **`Event queue full (... events), dropped the oldest event`:** BaSyx is slower than the incoming OPC UA events.
	Raise `EVENT_QUEUE_MAXSIZE` or fix the BaSyx connection; the total number of dropped events is printed at shutdown.
- **No OPC UA events:** Verify `UA_MACHINE_INSTANCE_NODEID` and the namespace/model of the target server.
	The client subscribes to `JobOrderResults` and filters for its first `GeneratesEvent` type; a log message
	about raising an ISA-95 event does not by itself prove that this source publishes a matching notification.
	Check the event's actual type and source, and that `JobOrderResults` has the `SubscribeToEvents` bit set
	in its `EventNotifier` attribute. The client warns if that bit is not advertised, even if the server
	accepts the subscription. Fix the server's event notifier and event routing if needed.
- **Job events visible in another client but not here:** Check the user's `ReceiveEvents`
	permission on both the event type and source. An anonymous session may be allowed to
	subscribe but not receive those events.
- **`Could not connect to OPC UA server ...`:** The client keeps retrying (unless `UA_CONNECT_MAX_ATTEMPTS` limits it),
	which is useful when the OPC UA server starts after this container.
- **Timeouts:** Increase `UA_REQUEST_TIMEOUT`/`AAS_REQUEST_TIMEOUT` and check server connectivity.

## Local CI check before commit

Use this script to run local equivalents of all GitHub workflows (`pylint`, `pytest`, `container build`) before committing:

```bash
python scripts/run_local_workflows.py
```

Optional skips:

```bash
python scripts/run_local_workflows.py --skip-container
python scripts/run_local_workflows.py --skip-pylint
python scripts/run_local_workflows.py --skip-pytest
```

The script returns exit code `0` only if all selected checks pass.

## Logs

```
Connected to OPC UA Server at opc.tcp://opcua.umati.app:4843
Namespace Array: ['http://opcfoundation.org/UA/', 'urn:SampleServer', 'http://opcfoundation.org/UA/DI/', 'http://opcfoundation.org/UA/Machinery/', 'http://opcfoundation.org/UA/IA/', 'http://opcfoundation.org/UA/MachineTool/', 'http://opcfoundation.org/UA/PlasticsRubber/GeneralTypes/', 'http://opcfoundation.org/UA/PlasticsRubber/IMM2MES/', 'http://opcfoundation.org/UA/PlasticsRubber/ImmToRobot/', 'http://opcfoundation.org/UA/PlasticsRubber/umati/OPC40079ForUmati/', 'http://opcfoundation.org/UA/PlasticsRubber/TCD/', 'http://opcfoundation.org/UA/PlasticsRubber/HotRunner/', 'http://opcfoundation.org/UA/PlasticsRubber/LDS/', 'http://opcfoundation.org/UA/PlasticsRubber/Extrusion_v2/GeneralTypes/', 'http://opcfoundation.org/UA/PlasticsRubber/Extrusion_v2/Cutter/', 'http://opcfoundation.org/UA/PlasticsRubber/Extrusion_v2/HaulOff/', 'http://opcfoundation.org/UA/PlasticsRubber/Extrusion_v2/Corrugator/', 'http://opcfoundation.org/UA/PlasticsRubber/Extrusion_v2/Extruder/', 'http://opcfoundation.org/UA/PlasticsRubber/umati/generic/', 'http://opcfoundation.org/UA/Robotics/', 'http://opcfoundation.org/UA/Woodworking/', 'http://opcfoundation.org/UA/LaserSystems/', 'http://opcfoundation.org/UA/ISA95-JOBCONTROL_V2/', 'http://opcfoundation.org/UA/Machinery/Jobs/', 'http://opcfoundation.org/UA/Dictionary/IRDI', 'http://opcfoundation.org/UA/PADIM/', 'http://opcfoundation.org/UA/Machinery/ProcessValues/', 'http://opcfoundation.org/UA/MetalForming/', 'http://opcfoundation.org/UA/ECM/', 'http://opcfoundation.org/UA/Machinery/Energy/', 'http://umati.org/UA/ShowCaseMachineTool/', 'http://yourorganisation.org/MachineTool-Example/', 'http://vdma.org/OPCRoboticsTestServer/', 'http://samplemanufacturer.com/umati_plasticsrubber_generic_sample_instance/', 'http://samplemanufacturer.com/umati_OPC40077_sample_instance/', 'http://samplemanufacturer.org/opc40079forumati_sample_instance/', 'http://samplemanufacturer.com/umati_opc40084-3_sample_instance/', 'http://samplemanufacturer.org/umati_opc40082-1_sample_instance/', 'http://samplemanufacturer.org/umati_opc40082-2_sample_instance/', 'http://samplemanufacturer.org/umati_opc40082-3_sample_instance/', 'http://samplemanufacturer.org/umati_opc40084-9_sample_instance/', 'http://samplemanufacturer.org/umati_opc40084-11_sample_instance/', 'http://basyskom.com/woodworking_demo/', 'http://opcfoundation.org/UA/PAEFS/', 'http://umati.org/UA/1.5/brownfield/', 'http://vdma.org/UA/LaserSystem-Example/', 'https://www.grinding.ch/UA/instances/umati/', 'http://schulergroup.com/UA/example/', 'http://vdw.de/UA/MachineTool/Energy-Example/', 'http://MyControledMachine-Namespace/UA', 'http://mynewmachinenamespace/UA']
Found OPC for DI namespace with index: 2
Found OPC for Machinery namespace with index: 3
Found OPC for Machinery Jobs namespace with index: 23
Found machine instance (ns=49;s=MyControledMachine): MyControledMachine
Read machine identification properties: {'ProductInstanceUri': 'ProductInstanceUri-123', 'Manufacturer': {'Encoding': 0, 'Text': 'Andreas Heine', 'Locale': None}, 'SerialNumber': 'SerialNumber-123'}
AAS registration for id: MyControledMachine, status: 204 [Asset Administration Shell Descriptor updated successfully]
Submodel registration for id: Machinery Identification ProductInstanceUri-123, status: 201 [Submodel created successfully]
Created/Updated AAS for machine identification nsu=http://MyControledMachine-Namespace/UA;s=MyControledMachine {'ProductInstanceUri': 'ProductInstanceUri-123', 'Manufacturer': {'Encoding': 0, 'Text': 'Andreas Heine', 'Locale': None}, 'SerialNumber': 'SerialNumber-123'}
Found OPC for Machinery BuildingBlocks node: LocalizedText(Locale=None, Text='MachineryBuildingBlocks')
Found OPC for Machinery JobManagement node: LocalizedText(Locale=None, Text='JobManagement')
Found OPC for Machinery JobOrderResults node: LocalizedText(Locale=None, Text='JobOrderResults')
Found 1 GeneratesEvent references from Machinery JobOrderResults node
Using EventType-NodeId's: MyControledMachineJobOrderResultStatusEventType [ns=49;i=1004] for subscription
Requested session timeout to be 300000ms, got 3000000ms instead
Deprecated since spec 1.04, call load_data_type_definitions
Revised values returned differ from subscription values: CreateSubscriptionResult(SubscriptionId=592247, RevisedPublishingInterval=1000.0, RevisedLifetimeCount=6750, RevisedMaxKeepAliveCount=2250)
Received new Event of type: MyControledMachineJobOrderResultStatusEventType [ns=49;i=1004] processing...
AAS registration for id: test_12346789, status: 201 [Asset Administration Shell Descriptor created successfully]
Submodel registration for id: JobOrder test_12346789, status: 201 [Submodel created successfully]
Submodel registration for id: JobState test_12346789, status: 201 [Submodel created successfully]
Received new Event of type: MyControledMachineJobOrderResultStatusEventType [ns=49;i=1004] processing...
AAS registration for id: test_12346789, status: 204 [Asset Administration Shell Descriptor updated successfully]
Submodel registration for id: JobOrder test_12346789, status: 204 [Submodel updated successfully]
Submodel registration for id: JobState test_12346789, status: 204 [Submodel updated successfully]
Received new Event of type: MyControledMachineJobOrderResultStatusEventType [ns=49;i=1004] processing...
AAS registration for id: test_12346789, status: 204 [Asset Administration Shell Descriptor updated successfully]
Submodel registration for id: JobOrder test_12346789, status: 204 [Submodel updated successfully]
Submodel registration for id: JobState test_12346789, status: 204 [Submodel updated successfully]
```
