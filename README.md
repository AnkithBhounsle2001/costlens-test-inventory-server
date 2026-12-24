# Inventory App on AWS

A small server-based stock app used to test cloud cost reviews: an internal load balancer in front of two EC2 app
servers, and RDS PostgreSQL with a standby copy. A scheduled Lambda sends test traffic on weekdays, 9 am to 7 pm IST.
The Azure version is on the `azure` branch.

![Architecture](architecture.png)

Only the design is here so far. The Terraform code comes later.

## Tags

Every resource that supports tags gets these: `env`, `owner`, `product` (`inventory-app`), `cost-center`, `backup`,
`managed-by`, `auto-stop`, `expiration-date`.
