"""Session policy compiler."""
import json
from typing import Dict, Any, List
from models import SessionPolicyRequest, PolicyAction, PolicyResource
from utils.exceptions import PolicyValidationError
from utils.crypto import sanitize_arn, validate_action, compute_hash
from utils.config import config


class PolicyCompiler:
    """Compile structured policy requests into IAM session policies."""
    
    ALLOWED_SERVICES = {
        's3', 'dynamodb', 'ec2', 'lambda', 'sqs', 'sns', 
        'cloudwatch', 'logs', 'secretsmanager', 'ssm',
        'rds', 'ecs', 'ecr', 'elasticache', 'kinesis',
    }
    
    def compile_policy(self, request: SessionPolicyRequest) -> Dict[str, Any]:
        """Compile a session policy from structured request."""
        self._validate_request(request)
        
        statements = []
        
        for action in request.actions:
            for resource in request.resources:
                statement = self._build_statement(action, resource, request.conditions)
                statements.append(statement)
        
        policy = {
            'Version': '2012-10-17',
            'Statement': statements
        }
        
        self._validate_policy_size(policy)
        
        return policy
    
    def _validate_request(self, request: SessionPolicyRequest) -> None:
        """Validate policy request."""
        if not request.actions:
            raise PolicyValidationError("No actions specified")
        
        if not request.resources:
            raise PolicyValidationError("No resources specified")
        
        if request.ttl < config.MIN_SESSION_DURATION:
            raise PolicyValidationError(
                f"TTL must be at least {config.MIN_SESSION_DURATION} seconds"
            )
        
        if request.ttl > config.MAX_SESSION_DURATION:
            raise PolicyValidationError(
                f"TTL must not exceed {config.MAX_SESSION_DURATION} seconds"
            )
        
        for action in request.actions:
            self._validate_action(action)
        
        for resource in request.resources:
            self._validate_resource(resource)
    
    def _validate_action(self, action: PolicyAction) -> None:
        """Validate action specification."""
        if action.service not in self.ALLOWED_SERVICES:
            raise PolicyValidationError(
                f"Service not allowed: {action.service}"
            )
        
        for act in action.actions:
            if not validate_action(f"{action.service}:{act}"):
                raise PolicyValidationError(f"Invalid action format: {act}")
    
    def _validate_resource(self, resource: PolicyResource) -> None:
        """Validate resource specification."""
        if not resource.arns:
            raise PolicyValidationError("Resource must specify at least one ARN")
        
        for arn in resource.arns:
            try:
                sanitize_arn(arn)
            except ValueError as e:
                raise PolicyValidationError(str(e))
            
            if '*' in arn and not self._is_safe_wildcard(arn):
                raise PolicyValidationError(
                    f"Unsafe wildcard in ARN: {arn}"
                )
    
    def _is_safe_wildcard(self, arn: str) -> bool:
        """Check if wildcard usage is safe."""
        parts = arn.split(':')
        if len(parts) < 6:
            return False
        
        if parts[5] == '*':
            return False
        
        if arn.count('*') > 1:
            return False
        
        return True
    
    def _build_statement(self, action: PolicyAction, resource: PolicyResource,
                        conditions: Dict[str, Any] = None) -> Dict[str, Any]:
        """Build an IAM policy statement."""
        statement = {
            'Effect': 'Allow',
            'Action': [f"{action.service}:{a}" for a in action.actions],
            'Resource': resource.arns,
        }
        
        if conditions:
            sanitized_conditions = self._sanitize_conditions(conditions)
            if sanitized_conditions:
                statement['Condition'] = sanitized_conditions
        
        return statement
    
    def _sanitize_conditions(self, conditions: Dict[str, Any]) -> Dict[str, Any]:
        """Sanitize condition operators."""
        allowed_operators = {
            'StringEquals', 'StringLike', 'StringNotEquals',
            'DateGreaterThan', 'DateLessThan',
            'IpAddress', 'NotIpAddress',
            'ArnLike', 'ArnEquals',
        }
        
        sanitized = {}
        for operator, values in conditions.items():
            if operator in allowed_operators:
                if isinstance(values, dict):
                    for key, value in values.items():
                        if '${' not in key and '#{' not in key:
                            if isinstance(value, str) and ('${' not in value and '#{' not in value):
                                if operator not in sanitized:
                                    sanitized[operator] = {}
                                sanitized[operator][key] = value
        
        return sanitized
    
    def _validate_policy_size(self, policy: Dict[str, Any]) -> None:
        """Validate policy size doesn't exceed limits."""
        policy_json = json.dumps(policy)
        if len(policy_json) > config.MAX_POLICY_SIZE:
            raise PolicyValidationError(
                f"Policy size ({len(policy_json)} bytes) exceeds limit "
                f"({config.MAX_POLICY_SIZE} bytes)"
            )
    
    def compute_policy_hash(self, policy: Dict[str, Any]) -> str:
        """Compute hash of compiled policy."""
        return compute_hash(policy)
    
    def add_default_deny(self, policy: Dict[str, Any]) -> Dict[str, Any]:
        """Add default deny statement."""
        deny_statement = {
            'Effect': 'Deny',
            'Action': '*',
            'Resource': '*',
            'Condition': {
                'StringNotEquals': {
                    'aws:PrincipalTag/AssumeB ound': 'true'
                }
            }
        }
        
        policy['Statement'].append(deny_statement)
        return policy
