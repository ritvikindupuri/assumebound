#!/usr/bin/env python3
"""Generate AssumeBound architecture diagram."""
from diagrams import Diagram, Cluster, Edge
from diagrams.aws.compute import Lambda
from diagrams.aws.database import Dynamodb
from diagrams.aws.storage import S3 as S3Storage
from diagrams.aws.security import KMS, IAM, IdentityAndAccessManagementIam as IAMResource
from diagrams.aws.network import CloudFront
from diagrams.onprem.client import Client
from diagrams.onprem.vcs import Github
from diagrams.onprem.container import Docker
from diagrams.programming.framework import React
from diagrams.generic.os import Ubuntu
import os

# Set output format and graph attributes
graph_attr = {
    "fontsize": "16",
    "bgcolor": "white",
    "pad": "0.5",
    "nodesep": "0.8",
    "ranksep": "1.0",
    "splines": "ortho",
    "layout": "dot",
}

node_attr = {
    "fontsize": "12",
    "height": "1.2",
    "width": "1.2",
}

edge_attr = {
    "fontsize": "10",
}

with Diagram(
    "AssumeBound Architecture",
    filename="../assets/architecture",
    show=False,
    direction="LR",
    graph_attr=graph_attr,
    node_attr=node_attr,
    edge_attr=edge_attr,
    outformat="png"
):
    # Left side: AI Agents & Clients
    with Cluster("Identity Sources"):
        github_actions = Github("GitHub\nActions")
        k8s = Docker("Kubernetes\nService Account")
        cli_tool = Client("CLI Tool")
        mcp_client = Client("MCP Client\n(Cursor/Claude)")
        
    # Center top: Next.js Website
    with Cluster("Website (Vercel)"):
        website = React("Next.js\nDashboard")
        stripe_service = Ubuntu("Stripe\nBilling")
        website - Edge(label="checkout") - stripe_service
    
    # Center: Core API
    with Cluster("AssumeBound Core (AWS)"):
        api = Lambda("API Handler\n(Python)")
        
        with Cluster("Storage"):
            tenants_db = Dynamodb("Tenants")
            sessions_db = Dynamodb("Sessions")
            audit_db = Dynamodb("Audit Log")
            quotas_db = Dynamodb("Quotas")
            
        with Cluster("Security"):
            kms_key = KMS("Audit\nSigning Key")
            audit_bucket = S3Storage("Audit\nExports")
            
        checkpoint_fn = Lambda("Checkpoint\nFunction")
        
    # Right side: Customer AWS
    with Cluster("Customer AWS Account"):
        customer_role = IAM("AssumeBound\nTrust Role")
        customer_resources = IAMResource("Customer\nResources")
        customer_role - Edge(label="scoped policy") - customer_resources
    
    # Connections: Agents -> API
    github_actions >> Edge(label="OIDC token") >> api
    k8s >> Edge(label="SA token") >> api
    cli_tool >> Edge(label="API key") >> api
    mcp_client >> Edge(label="API key") >> api
    
    # Website -> API
    website >> Edge(label="manage tenants") >> api
    
    # API -> Storage
    api >> Edge(label="read/write") >> tenants_db
    api >> Edge(label="create session") >> sessions_db
    api >> Edge(label="hash chain") >> audit_db
    api >> Edge(label="check quota") >> quotas_db
    
    # API -> Customer AWS
    api >> Edge(label="AssumeRole\n+ external ID") >> customer_role
    
    # Audit flow
    audit_db >> Edge(label="DDB Stream") >> checkpoint_fn
    checkpoint_fn >> Edge(label="KMS Sign") >> kms_key
    checkpoint_fn >> Edge(label="export") >> audit_bucket
    
    # Website billing
    stripe_service >> Edge(label="webhook") >> website
    website >> Edge(label="update tier") >> api

print("Architecture diagram generated at ../assets/architecture.png")
