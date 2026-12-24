# Inventory App

A small server-based stock app used to test cloud cost reviews. The same app is built on two clouds, each in its own
branch.

| Branch | Cloud | Built with |
|---|---|---|
| [`aws`](../../tree/aws) | AWS: load balancer, EC2, RDS PostgreSQL (design only so far) | Terraform |
| [`azure`](../../tree/azure) | Azure: load balancer, virtual machines, PostgreSQL Flexible Server, Functions | Terraform |

Each branch has its own README with the architecture, setup and deployment steps. Nothing is deployed from `main`.
