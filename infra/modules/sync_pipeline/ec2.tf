# ec2.tf — Dedicated synchronous receiver EC2 instance + dataflow endpoint group
#
# Unlike modules/sdr_pipeline's aggregation instance (launched stopped, started
# post-hoc by a Trigger Lambda after data already sits in S3), this instance
# must be RUNNING and ready before AOS: there is no S3 buffer in the synchronous
# path, so a late start loses the pass outright. The instance runs the AWS
# Dataflow Endpoint Application (DDX) from a pinned AWS AMI; DDX terminates the
# DTLS session and hands plain UDP to the listener service on the loopback.
# Nothing is armed per contact: the receiver_arm Lambda (lambda.tf, PREPASS
# trigger in eventbridge.tf) tags the contact id, starts the instance and
# verifies readiness. Design: .kiro/specs/sync-receiver-ddx/design.md.

###############################################################################
# AMI, networking
###############################################################################

# The AMI is pinned by id (var.receiver_ami_id), never looked up with most_recent.
# This data source only reads the pinned image back so the instance precondition
# can check owner and name at plan time. If AWS withdraws the image the plan
# fails early, by design.
data "aws_ami" "receiver" {
  owners = ["575398917104"]

  filter {
    name   = "image-id"
    values = [var.receiver_ami_id]
  }
}

data "aws_vpc" "default" {
  default = true
}

data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }
}

###############################################################################
# Security Group
###############################################################################

resource "aws_security_group" "receiver" {
  name        = "${var.project_name}-sync-receiver"
  description = "Synchronous receiver EC2 -- UDP ingress from Ground Stations dataflow endpoint only; SSM outbound HTTPS only"
  vpc_id      = data.aws_vpc.default.id

  # Two-SG pattern (D8): this is the INSTANCE SG, worn by both receiver ENIs.
  # Ground Station creates its X-ENI in our subnet with the separate endpoint
  # SG (aws_security_group.dataflow_endpoint) and sends UDP to the receiver, so
  # this SG allows UDP from the endpoint SG (and replies back to it, D-2).
  # The Ground Station prefix list (public IPs) is the agent pattern and does
  # not apply here.
  # https://docs.aws.amazon.com/ground-station/latest/ug/dataflows.vpc-configuration.html
  # Step A keeps the two legacy self rules below; Step C removes them after the
  # first good contact on the endpoint SG.
  # NOTE: the SG description above is immutable (change forces replacement);
  # it is left as is on purpose.
  ingress {
    description     = "Ground Station dataflow stream from the endpoint SG (X-ENI)"
    from_port       = var.receiver_wan_port
    to_port         = var.receiver_wan_port
    protocol        = "udp"
    security_groups = [aws_security_group.dataflow_endpoint.id]
  }

  egress {
    description     = "UDP replies to the endpoint SG (X-ENI)"
    from_port       = var.receiver_wan_port
    to_port         = var.receiver_wan_port
    protocol        = "udp"
    security_groups = [aws_security_group.dataflow_endpoint.id]
  }

  ingress {
    description = "Ground Station dataflow stream from the DFEG ENI (self)"
    from_port   = var.receiver_wan_port
    to_port     = var.receiver_wan_port
    protocol    = "udp"
    self        = true
  }

  egress {
    description = "Ground Station dataflow stream from DFEG ENI to receiver (self)"
    from_port   = var.receiver_wan_port
    to_port     = var.receiver_wan_port
    protocol    = "udp"
    self        = true
  }

  egress {
    description = "HTTPS outbound for SSM and S3 access"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = merge(var.tags, {
    Name    = "${var.project_name}-sync-receiver"
    Service = "sync-pipeline"
  })

  lifecycle {
    # A cross-variable validation needs Terraform 1.9; the module supports >= 1.5,
    # so the WAN/LAN port difference is checked here at plan time instead.
    precondition {
      condition     = var.receiver_wan_port != var.receiver_lan_port
      error_message = "receiver_wan_port and receiver_lan_port must differ (WAN = DTLS port on the dataflow ENI, LAN = loopback port read by the listener)."
    }
  }
}

# Endpoint SG (D8): worn by the Ground Station X-ENI (once the DFEG uses it,
# Step B) and by the network canary. Standalone rules, no default allow-all
# egress (the provider removes it for VPC SGs; the plan must show it absent).
resource "aws_security_group" "dataflow_endpoint" {
  name        = "${var.project_name}-sync-dataflow-endpoint"
  description = "Ground Station dataflow endpoint ENI (X-ENI) and canary - UDP to the receiver SG only"
  vpc_id      = data.aws_vpc.default.id

  tags = merge(var.tags, {
    Name    = "${var.project_name}-sync-dataflow-endpoint"
    Service = "sync-pipeline"
  })
}

resource "aws_vpc_security_group_egress_rule" "endpoint_to_receiver" {
  security_group_id            = aws_security_group.dataflow_endpoint.id
  referenced_security_group_id = aws_security_group.receiver.id
  ip_protocol                  = "udp"
  from_port                    = var.receiver_wan_port
  to_port                      = var.receiver_wan_port
  description                  = "DTLS stream from the endpoint ENI to the receiver ENI"
}

resource "aws_vpc_security_group_ingress_rule" "endpoint_from_receiver" {
  security_group_id            = aws_security_group.dataflow_endpoint.id
  referenced_security_group_id = aws_security_group.receiver.id
  ip_protocol                  = "udp"
  from_port                    = var.receiver_wan_port
  to_port                      = var.receiver_wan_port
  description                  = "Reverse UDP path from the receiver ENI (kept per D-2)"
}

###############################################################################
# IAM Role and Instance Profile
###############################################################################

resource "aws_iam_role" "receiver_ec2" {
  name        = "${var.project_name}-sync-receiver-ec2"
  description = "Allows the synchronous receiver EC2 instance to access its S3 bucket, KMS, and SSM"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "ec2.amazonaws.com" }
        Action    = "sts:AssumeRole"
      }
    ]
  })

  tags = merge(var.tags, {
    Name    = "${var.project_name}-sync-receiver-ec2"
    Service = "sync-pipeline"
  })
}

resource "aws_iam_role_policy" "receiver_ec2" {
  name = "${var.project_name}-sync-receiver-ec2-policy"
  role = aws_iam_role.receiver_ec2.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "S3ReadWriteOutputBucket"
        Effect = "Allow"
        Action = [
          "s3:GetObject",
          "s3:PutObject",
        ]
        Resource = "${aws_s3_bucket.sync_output.arn}/*"
      },
      {
        Sid      = "S3ListOutputBucket"
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = aws_s3_bucket.sync_output.arn
      },
      {
        Sid    = "KMSAccess"
        Effect = "Allow"
        Action = [
          "kms:Encrypt",
          "kms:Decrypt",
          "kms:GenerateDataKey",
        ]
        Resource = var.kms_key_arn
      },
      # CloudWatch Metrics — emit OptDriftDetected from the SSM drift-check script
      # (ssm_drift_check.tf). Namespace-conditioned to SyncPipeline, matching the
      # PutMetricData pattern used across the pipeline modules.
      # Resource must be "*" — cloudwatch:PutMetricData does not support resource ARNs.
      {
        Sid      = "PutMetricDataDriftCheck"
        Effect   = "Allow"
        Action   = ["cloudwatch:PutMetricData"]
        Resource = "*"
        Condition = {
          StringEquals = {
            "cloudwatch:namespace" = "SyncPipeline"
          }
        }
      },
    ]
  })
}

resource "aws_iam_role_policy_attachment" "receiver_ec2_ssm" {
  role       = aws_iam_role.receiver_ec2.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "receiver_ec2" {
  name = "${var.project_name}-sync-receiver-ec2"
  role = aws_iam_role.receiver_ec2.name

  tags = merge(var.tags, {
    Name    = "${var.project_name}-sync-receiver-ec2"
    Service = "sync-pipeline"
  })
}

###############################################################################
# EC2 Instance -- stopped between passes; started at PREPASS by lambda.tf
###############################################################################

# Provisioning is user data (files/receiver_user_data.sh.tftpl, a thin bootstrap
# that fetches and runs sync_receiver_provision.sh from S3). The provisioning
# script's sha256 is embedded in the rendered user data, so changing that script
# changes the user data and replaces the instance (user_data_replace_on_change).
# Runtime scripts are pulled from S3 at boot by an on-instance unit (s3.tf) and
# are deliberately not hash-pinned here (design 5.2). RT-STPS is NOT installed
# here: it runs in the shared Batch aggregation job.
resource "aws_instance" "receiver" {
  ami           = var.receiver_ami_id
  instance_type = var.receiver_instance_type

  user_data = templatefile("${path.module}/../../../scripts/receiver_user_data.sh.tftpl", {
    sync_bucket              = aws_s3_bucket.sync_output.id
    receiver_dataflow_ip     = aws_network_interface.receiver.private_ip
    receiver_wan_port        = var.receiver_wan_port
    receiver_lan_port        = var.receiver_lan_port
    receiver_dataflow_device = var.receiver_dataflow_device
    ddx_max_wan_rate_bps     = var.ddx_max_wan_rate_bps
    provision_sha256         = filesha256("${path.module}/../../../scripts/sync_receiver_provision.sh")
  })
  user_data_replace_on_change = true

  subnet_id              = data.aws_subnets.default.ids[0]
  vpc_security_group_ids = [aws_security_group.receiver.id]
  iam_instance_profile   = aws_iam_instance_profile.receiver_ec2.name

  root_block_device {
    volume_type           = "gp3"
    volume_size           = var.receiver_root_volume_gb
    encrypted             = true
    kms_key_id            = var.kms_key_arn
    delete_on_termination = true

    tags = merge(var.tags, {
      Name    = "${var.project_name}-sync-receiver-root"
      Service = "sync-pipeline"
    })
  }

  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
    http_endpoint               = "enabled"
    # The listener reads its contact id from the instance tag SyncContactId over IMDS.
    instance_metadata_tags = "enabled"
  }

  monitoring = true

  tags = merge(var.tags, {
    Name    = "${var.project_name}-sync-receiver"
    Service = "sync-pipeline"
  })

  # The first boot fetches the provisioning script and MANIFEST.sha256 from S3,
  # so the objects must exist before the instance is created.
  depends_on = [
    aws_s3_object.receiver_scripts,
    aws_s3_object.receiver_manifest,
  ]

  lifecycle {
    # ami is NOT ignored: the pinned id is the contract (a change replaces the
    # instance on purpose). root_block_device: encryption/size drift on the
    # existing volume must not force a replacement. SyncContactId is written at
    # runtime by the receiver_arm Lambda (CreateTags), not by Terraform.
    ignore_changes = [root_block_device, tags["SyncContactId"]]

    precondition {
      condition     = data.aws_ami.receiver.owner_id == "575398917104" && startswith(data.aws_ami.receiver.name, "groundstation-al2023-ddx2.6.2-ami-")
      error_message = "receiver_ami_id must be the AWS Ground Station DDX 2.6.2 image: owner 575398917104, name starting with groundstation-al2023-ddx2.6.2-ami-."
    }
  }
}

###############################################################################
# Task 9.3 (REL-6) — Fixed-IP secondary ENI
#
# The receiver EC2 is started and stopped per contact. A stop/start cycle can
# reassign the primary interface's (eth0) private IP, silently moving the
# address out from under the Ground Station dataflow endpoint group binding
# (which is fixed at apply time). REL-6 fix: create a secondary ENI whose
# private IP is assigned once by AWS and held stable for the lifetime of the
# ENI, independent of instance stop/start cycles.
#
# The dataflow endpoint group (below) binds to aws_network_interface.receiver
# .private_ip rather than aws_instance.receiver.private_ip, so the GS binding
# cannot be silently broken.
#
# Inside the instance this ENI is eth1 (var.receiver_dataflow_device): the DDX
# binds the WAN stream (DTLS, var.receiver_wan_port) on its IP only.
###############################################################################

resource "aws_network_interface" "receiver" {
  subnet_id       = data.aws_subnets.default.ids[0]
  security_groups = [aws_security_group.receiver.id]
  description     = "Stable secondary ENI for Ground Station dataflow endpoint binding (REL-6) -- IP persists across instance stop/start"

  tags = merge(var.tags, {
    Name    = "${var.project_name}-sync-receiver-eni"
    Service = "sync-pipeline"
  })
}

# Attach as device_index=1 (secondary). The instance's primary interface
# (device_index=0) is expressed via the top-level subnet_id +
# vpc_security_group_ids arguments on aws_instance.receiver. The AWS provider
# ~>5.0 does not allow mixing inline network_interface blocks with those
# top-level arguments, so the secondary attachment is expressed as a separate
# aws_network_interface_attachment resource rather than an inline block on the
# instance.
resource "aws_network_interface_attachment" "receiver" {
  instance_id          = aws_instance.receiver.id
  network_interface_id = aws_network_interface.receiver.id
  device_index         = 1
}

###############################################################################
# Elastic IP on the PRIMARY ENI (eth0) for SSM + S3 egress
#
# The instance has a secondary ENI (device_index 1), so AWS does not
# auto-assign a public IP. With no NAT and no VPC endpoint, the instance could
# not reach SSM (Run Command) or S3 (upload). An EIP on the primary ENI gives
# it an egress path via the IGW (~3.6 USD/month). The dataflow ENI and the
# endpoint group binding are untouched.
###############################################################################

# The EIP is the allocation only. The association is a separate resource: when
# the instance is replaced, an association argument on aws_eip made the
# provider re-associate with the stale (terminated) instance id from state
# (InvalidInstanceID, cutover 2026-12-11). Do not set network_interface or
# associate_with_private_ip here; the provider docs say not to mix them with
# aws_eip_association.
# The one-time import of eipassoc-069b608fead234194 (adoption, 2026-12-11) was
# removed: that association was destroyed by the instance replacement and is
# recreated by this config. From now on an instance replacement only replaces
# aws_eip_association (it references the instance); aws_eip has no instance
# argument and is not updated, so the stale-instance failure cannot recur.
resource "aws_eip" "receiver" {
  domain = "vpc"

  tags = merge(var.tags, {
    Name    = "${var.project_name}-sync-receiver-eip"
    Service = "sync-pipeline"
  })
}

resource "aws_eip_association" "receiver" {
  allocation_id        = aws_eip.receiver.id
  network_interface_id = aws_instance.receiver.primary_network_interface_id
  private_ip_address   = aws_instance.receiver.private_ip
  allow_reassociation  = true
}

###############################################################################
# Dataflow Endpoint Group -- the live network endpoint Ground Station streams
# demod/decoded data to during the contact
###############################################################################

locals {
  dataflow_endpoint_name = "${var.project_name}-${var.environment}-sync-endpoint"
}

resource "awscc_groundstation_dataflow_endpoint_group" "receiver" {
  endpoint_details = [
    {
      endpoint = {
        name = local.dataflow_endpoint_name
        address = {
          # REL-6: bind to the secondary ENI's stable IP, not aws_instance
          # .receiver.private_ip. The ENI IP is assigned once and does not
          # change on instance stop/start, so the GS dataflow binding is safe.
          name = aws_network_interface.receiver.private_ip
          port = var.receiver_wan_port
        }
        mtu = 1500
      }
      security_details = {
        role_arn           = aws_iam_role.dfeg.arn
        security_group_ids = [aws_security_group.dataflow_endpoint.id]
        subnet_ids         = [data.aws_subnets.default.ids[0]]
      }
    }
  ]

  tags = [
    { key = "Name", value = local.dataflow_endpoint_name },
    { key = "Project", value = var.project_name },
  ]
}
