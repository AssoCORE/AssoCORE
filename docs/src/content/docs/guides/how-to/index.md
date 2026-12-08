---
title: How-To Guides
description: Practical guides for specific tasks in AssoCORE
---

Practical, step-by-step guides for specific tasks and workflows in AssoCORE.

## DevOps & Deployment

### [Docker Basics](./docker-basics/)

Complete beginner's guide to Docker concepts and commands. Learn about containers, images, docker-compose, and how everything works together.

**Perfect for:** Team members who are new to Docker and containerization.

---

### [Docker Development and Production](./docker-dev-prod/)

Master Docker development and production workflows with profiles. Learn to use hot-reload for development, build optimized production images, and use interactive deployment scripts.

**Perfect for:** Daily development work, testing production builds locally, and understanding multi-stage Dockerfiles.

---

### [Docker Deployment with GHCR](./docker-deployment/)

Automated Docker image builds using GitHub Actions and GitHub Container Registry (GHCR). Learn to publish container images for production deployments.

**Perfect for:** CI/CD pipelines, publishing releases, and container registry workflows.

---

### [Kubernetes Deployment](./kubernetes-deployment/)

Deploy AssoCORE on Kubernetes using k3d. Includes complete kubectl reference and troubleshooting guide.

**Perfect for:** Getting your first Kubernetes cluster running and understanding the basics.

---

### [Observability & Monitoring](./observability-monitoring/)

Monitor your AssoCORE deployment with Prometheus and Grafana. Set up dashboards, alerts, and understand what's happening in your cluster.

**Perfect for:** Understanding cluster health, troubleshooting performance issues, and setting up production monitoring.

---

### [Secrets Management](./secrets-management/)

Securely manage passwords, database credentials, and other secrets using .env files and Kubernetes secrets. Includes password generation, best practices, and production recommendations.

**Perfect for:** Setting up secure credentials for local development, understanding secrets management, and preparing for production deployments.

---

### [K3s Cluster Setup](./k3s-cluster-setup/)

Complete guide to setting up Kubernetes with k3s - from development (k3d) to production high availability clusters. Includes hardware requirements, network configuration, and data sovereignty checklist.

**Perfect for:** Setting up your own Kubernetes cluster with full data control, whether for development or production use.

---

### [Kubernetes App Deployment](./kubernetes-app-deployment/)

Deploy the full AssoCORE application stack to Kubernetes. Covers MariaDB, Redis, Backend, Frontend, and NextCloud with secrets management, troubleshooting, and production checklist.

**Perfect for:** Deploying all AssoCORE services to your Kubernetes cluster and understanding the complete architecture.

---

### [Stripe Setup](./stripe-setup/)

The Stripe keys AssoCORE needs, the dashboard settings, and how webhooks reach the backend in development and production.

**Perfect for:** Setting up payments on a dev machine or a new deployment.

---

## Coming Soon

More guides are being added regularly. Topics will include:

- Database Management
- Backup and Restore
- Security Hardening
- Performance Optimization
- CI/CD Pipelines
- Multi-Environment Deployment
