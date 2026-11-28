"""CDK StorageStack provisioning DynamoDB tables for IncidentLedger and ServiceDependencyGraph."""

from __future__ import annotations

from aws_cdk import CfnOutput, RemovalPolicy, Stack
from aws_cdk import aws_dynamodb as dynamodb
from constructs import Construct


class StorageStack(Stack):
    """Stateful storage resources using on-demand DynamoDB for near-zero idle cost."""

    def __init__(self, scope: Construct, construct_id: str, **kwargs: object) -> None:
        super().__init__(scope, construct_id, **kwargs)

        self.incident_ledger_table = dynamodb.Table(
            self,
            "IncidentLedgerTable",
            table_name="IncidentLedger",
            partition_key=dynamodb.Attribute(
                name="incident_id",
                type=dynamodb.AttributeType.STRING,
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=RemovalPolicy.DESTROY,
        )

        self.service_graph_table = dynamodb.Table(
            self,
            "ServiceDependencyGraphTable",
            table_name="ServiceDependencyGraph",
            partition_key=dynamodb.Attribute(
                name="pk",
                type=dynamodb.AttributeType.STRING,
            ),
            sort_key=dynamodb.Attribute(
                name="sk",
                type=dynamodb.AttributeType.STRING,
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=RemovalPolicy.DESTROY,
        )

        CfnOutput(
            self,
            "IncidentLedgerTableName",
            value=self.incident_ledger_table.table_name,
        )
        CfnOutput(
            self,
            "ServiceDependencyGraphTableName",
            value=self.service_graph_table.table_name,
        )
