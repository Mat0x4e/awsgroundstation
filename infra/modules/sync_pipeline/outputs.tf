output "output_bucket_name" {
  description = "Name of the sync pipeline output S3 bucket"
  value       = aws_s3_bucket.sync_output.id
}

output "output_bucket_arn" {
  description = "ARN of the sync pipeline output S3 bucket"
  value       = aws_s3_bucket.sync_output.arn
}

output "mission_profile_arn" {
  description = "ARN of the synchronous NOAA-20 Ground Station mission profile"
  value       = awscc_groundstation_mission_profile.noaa20_sync.arn
}

output "dataflow_endpoint_group_arn" {
  description = "ARN of the receiver's Ground Station dataflow endpoint group"
  value       = awscc_groundstation_dataflow_endpoint_group.receiver.arn
}

output "receiver_instance_id" {
  description = "ID of the sync receiver EC2 instance"
  value       = aws_instance.receiver.id
}

output "state_machine_arn" {
  description = "ARN of the sync pipeline Step Functions state machine"
  value       = aws_sfn_state_machine.sync_pipeline.arn
}

output "receiver_arm_lambda_arn" {
  description = "ARN of the Receiver Arm Lambda function"
  value       = aws_lambda_function.receiver_arm.arn
}

output "receiver_arm_lambda_function_name" {
  description = "Function name of the Receiver Arm Lambda"
  value       = aws_lambda_function.receiver_arm.function_name
}

output "receiver_public_ip" {
  description = "Elastic IP on the sync receiver primary ENI (SSM and S3 egress)"
  value       = aws_eip.receiver.public_ip
}

output "receiver_dataflow_ip" {
  description = "Stable private IP of the dataflow ENI (eth1 in the receiver): the Ground Station endpoint address and the DDX WAN bind address"
  value       = aws_network_interface.receiver.private_ip
}

output "receiver_ami_id" {
  description = "Pinned DDX AMI id of the sync receiver"
  value       = var.receiver_ami_id
}

output "network_canary_function_name" {
  description = "Function name of the temporary network canary Lambda (null when disabled)"
  value       = var.enable_network_canary ? aws_lambda_function.network_canary[0].function_name : null
}

output "dataflow_endpoint_sg_id" {
  description = "ID of the Ground Station endpoint SG (X-ENI and canary)"
  value       = aws_security_group.dataflow_endpoint.id
}

output "receiver_sg_id" {
  description = "ID of the receiver instance SG (both receiver ENIs)"
  value       = aws_security_group.receiver.id
}

output "dfeg_role_arn" {
  description = "ARN of the dedicated dataflow endpoint group role"
  value       = aws_iam_role.dfeg.arn
}
