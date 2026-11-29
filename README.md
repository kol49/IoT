# DesignSpace — Smart Workspace for Designers

An IoT project for designers who want to understand and reproduce their preferred workspace conditions.

A desk-mounted sensor measures ambient light, temperature, and humidity. A dashboard shows current and historical readings, supports personal profiles for different creative activities, and provides in-app alerts when conditions remain outside the selected ranges.

## Project status

Business context, C4 architecture, Docker-based MQTT infrastructure, and a device simulator that sends readings and receives configuration and commands over MQTT are available. PostgreSQL storage and an MQTT ingestion service persist sensor readings. A Docker REST API exposes readings, history, status, profiles, and computed deviation alerts. A web dashboard displays current conditions, 24-hour history, status and alerts, and manages activity profiles through the API. Terraform code creates the Azure environment and starts the whole stack on a VM. The system is secured with TLS (MQTTS and HTTPS), mTLS device certificates and JWT authentication for the REST API. Real sensor firmware and full account/device provisioning remain planned.

## Documentation

- [Task #1 — Business context description](BUSINESS_CONTEXT.md): business problem, stakeholders, objectives, scope, five use cases, eight user stories, acceptance criteria, business rules, risks, and validation plan.
- [Task #2 — C4 architecture](docs/architecture/README.md): System Context and Container diagrams, proposed technologies, and architecture decisions.

- [Task #3 — MQTT broker infrastructure](infrastructure/mqtt/README.md): Docker setup, TLS, authentication, topic permissions, simulator, and integration checks.
- [Task #4 — IoT device simulator](device/simulator/README.md): realistic sensor readings, status and Last Will, retained profile/interval configuration, commands with acknowledgements, offline buffering, and demo scenarios.

- [Task #5 — Data Storage infrastructure](infrastructure/storage/README.md): PostgreSQL, MQTT ingestion, validation, persistent storage, and backup/restore.

- [Task #6 — Web server and REST API](services/api/README.md): FastAPI, bearer authentication, workspace queries, profiles, alerts, and OpenAPI documentation.

- [Task #7 — Cloud cost calculator](docs/costs/README.md): Azure budget for 1,000 devices and 300 customers, itemized rates, workload assumptions, and reproducible calculations.

- [Task #8 — Frontend dashboard](services/frontend/README.md): browser dashboard for current readings, 24-hour history with gaps, sensor status, alerts, and profile management on top of the REST API; Docker/nginx deployment, mock API, and browser tests.

- [Bonus Task #9 — Infrastructure as Code](infrastructure/terraform/README.md): Terraform for an Azure VM, network and SSH-only security group; first-boot provisioning starts the MQTT broker, storage, API, dashboard and simulator.

- [Bonus Task #10 — Security](security/README.md): TLS for MQTT and the HTTPS dashboard, mTLS device certificates on the MQTT broker, and JWT authentication for the REST API.

## C4 architecture diagrams

These images capture the Task #2 proposal. Task #3 replaces device-to-API HTTPS ingestion with an MQTT broker and backend subscriber; see the infrastructure documentation for the updated flow.

### System Context

![DesignSpace System Context](docs/architecture/system-context.png)

### Containers

![DesignSpace Containers](docs/architecture/container.png)
