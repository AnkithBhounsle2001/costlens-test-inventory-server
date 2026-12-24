# Inventory App on Azure

A small server-based stock app on Azure: two app servers behind an internal load balancer, and a PostgreSQL database.
A load generator acts as the stock team on weekdays, 9 am to 7 pm IST. The AWS design is on the `aws` branch.

![Architecture](architecture-azure.png)

| Part | Azure service | File |
|---|---|---|
| Network: subnets for the servers, the database and the load generator; nothing reachable from the internet | Virtual network, network security group, private DNS zone | `network.tf` |
| Two app servers in zones 1 and 2, behind an internal load balancer | Linux virtual machines (Ubuntu 24.04 on Arm, D2pls_v6), Standard Load Balancer | `servers.tf`, `cloud-init.yaml.tftpl`, `src/server/` |
| Inventory database | Azure Database for PostgreSQL Flexible Server | `database.tf` |
| Load generator | Azure Functions, Flex Consumption plan, joined to the virtual network | `loadgen.tf`, `src/loadgen/` |
| Logs and metrics | Log Analytics, Application Insights, boot diagnostics | `main.tf` |
| Monthly cost alert | Cost Management budget | `budget.tf` |

## API

Served on port 80 of the internal load balancer (`10.20.1.10`), only inside the virtual network.

| Request | Does |
|---|---|
| `POST /items` | Adds an item from `sku`, `name`, `quantity` and `reorder_level` |
| `GET /items/{sku}` | Reads one item |
| `POST /items/{sku}/adjust` | Receives (`{"delta": 10}`) or ships (`{"delta": -3}`) stock; refuses to go below zero |
| `GET /items?low_stock=true` | Lists up to 50 items at or below their reorder level; all items without `low_stock` |
| `GET /health` | `200` when the server can reach the database, `503` when it can't |

Every answer has an `X-Served-By` header naming the server that handled it.

## Security

- No public endpoint. The servers have public IPs for outbound traffic only (package installs and updates). The network
  security group lets in only the load balancer's health probe and traffic from inside the virtual network.
- No passwords. The database accepts only Microsoft Entra sign-in. The servers sign in with their managed identity,
  using a token from the instance metadata service, and the database has no public network access.
- The servers' identity is the database's Entra administrator. That's broader than the app needs, but a least-privilege
  role would need a setup step run inside the private network.
- Admin access to the servers goes through `az vm run-command`. There is no SSH from outside. Azure requires a key for
  Linux sign-in, so Terraform makes one, but it is never used or shown.

## Tags

Every resource that supports tags gets these, set once in `variables.tf`: `env`, `owner`, `product`, `cost-center`,
`backup`, `managed-by`, `auto-stop`, `expiration-date`. `product` must be different for each architecture.

## Access you need

- **Contributor** on the subscription, or on one resource group (then set `create_resource_group = false`).
  No role assignments are needed.
- These resource providers registered in the subscription: `Microsoft.Compute`, `Microsoft.Network`,
  `Microsoft.DBforPostgreSQL`, `Microsoft.Web`, `Microsoft.App`, `Microsoft.Storage`, `Microsoft.Insights`,
  `Microsoft.OperationalInsights`, `Microsoft.ManagedIdentity`, `Microsoft.Consumption`.
- Quota for 4 vCPUs of the Dplsv6 family in the region, and the size allowed in zones 1 and 2:
  `az vm list-usage -l centralindia -o table` and `az vm list-skus -l centralindia --size Standard_D2pls_v6 --all -o table`.

## Deploy

You need Terraform 1.10 or later and the Azure CLI. Run these in PowerShell from this folder.

1. Sign in and pick the subscription:

   ```powershell
   az login
   az account set --subscription "<subscription ID>"
   ```

2. Terraform state goes in the shared `finops-costlens-tfstate` storage account. If it doesn't exist yet, create it as
   described in the Bookings API README (`azure` branch of `costlens-test-bookings-serverless`).

3. Copy `terraform.tfvars.example` to `terraform.tfvars` and `backend.hcl.example` to `backend.hcl`, and fill them in.
   Git ignores both copies.

4. Create the infrastructure. The servers install the app on first boot, which takes a few minutes.

   ```powershell
   $env:TF_DATA_DIR = "$env:LOCALAPPDATA\terraform-data\inventory-app-azure"   # keeps downloads out of synced folders
   terraform init "-backend-config=backend.hcl"
   terraform plan "-out=inventory.tfplan"
   terraform apply inventory.tfplan
   ```

   Terraform works only in the subscription in `terraform.tfvars`.

5. Upload the load generator's code: `.\deploy-code.ps1`.

6. Check a server:

   ```powershell
   az vm run-command invoke -g finops-costlens-inventory-app -n vm-inventory-app-1 --command-id RunShellScript --scripts "systemctl is-active inventory; curl -s localhost:8080/health"
   ```

Changing the app code or its settings replaces both servers on the next apply.

## Stop or remove

- Stop the load generator: set `traffic_enabled = false` in `terraform.tfvars`, then plan and apply. The servers and
  the database keep running and costing money.
- Remove everything except the state storage: `terraform destroy`. This deletes the stock data.

## Test

None of these need an Azure subscription.

```powershell
python -m pytest -q
terraform init "-backend=false"
terraform validate
terraform test
```
