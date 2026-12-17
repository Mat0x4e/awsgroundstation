# codebuild.tf - image build project for docker/polar2grid/Dockerfile.
#
# Same pattern as viirs_visualization.viirs_docker_build: native GitHub source,
# privileged docker build, push to the private ECR repo of this account.
# Run it manually (or with the owner's start-build):
#   aws codebuild start-build --project-name <project>-p2g-docker-build \
#     --source-version <branch> \
#     --environment-variables-override name=CMGDEM_SHA256,value=<sha256>,type=PLAINTEXT

resource "aws_codebuild_project" "p2g_docker_build" {
  # checkov:skip=CKV_AWS_316: privileged mode is required to run `docker build` inside CodeBuild.
  # Same setting as the existing VIIRS image build project.
  name          = "${var.project_name}-p2g-docker-build"
  description   = "Builds the Polar2Grid trial Docker image from GitHub and pushes it to the private ECR repo"
  build_timeout = 60
  service_role  = aws_iam_role.codebuild.arn

  artifacts {
    type = "NO_ARTIFACTS"
  }

  cache {
    type = "NO_CACHE"
  }

  environment {
    # Large: the conda solve and the ~1.3 GB env install are slow on MEDIUM.
    compute_type                = "BUILD_GENERAL1_LARGE"
    image                       = "aws/codebuild/standard:7.0"
    type                        = "LINUX_CONTAINER"
    image_pull_credentials_type = "CODEBUILD"
    privileged_mode             = true # required for docker build

    environment_variable {
      name  = "ECR_REPO_URL"
      value = aws_ecr_repository.polar2grid.repository_url
      type  = "PLAINTEXT"
    }

    environment_variable {
      name  = "ACCOUNT_ID"
      value = var.account_id
      type  = "PLAINTEXT"
    }

    environment_variable {
      name  = "CMGDEM_SHA256"
      value = var.cmgdem_sha256
      type  = "PLAINTEXT"
    }
  }

  source {
    type            = "GITHUB"
    location        = var.github_repo_url
    git_clone_depth = 1
    buildspec       = <<-EOT
      version: 0.2
      phases:
        pre_build:
          commands:
            - 'test -n "$CMGDEM_SHA256" || { echo "CMGDEM_SHA256 is empty - set the variable or override it at start-build"; exit 1; }'
            - echo Logging in to ECR...
            - aws ecr get-login-password --region $AWS_DEFAULT_REGION | docker login --username AWS --password-stdin $ACCOUNT_ID.dkr.ecr.$AWS_DEFAULT_REGION.amazonaws.com
        build:
          commands:
            - echo Building Polar2Grid image...
            - docker build -t $ECR_REPO_URL:latest --build-arg CMGDEM_SHA256=$CMGDEM_SHA256 -f docker/polar2grid/Dockerfile .
        post_build:
          commands:
            - echo Pushing to private ECR...
            - docker push $ECR_REPO_URL:latest
            - echo Done.
    EOT
  }

  source_version = var.source_version

  encryption_key = var.kms_key_arn

  logs_config {
    cloudwatch_logs {
      group_name  = "/aws/codebuild/${var.project_name}-p2g-docker-build"
      stream_name = "build"
      status      = "ENABLED"
    }

    s3_logs {
      status = "DISABLED"
    }
  }

  tags = merge(var.tags, {
    Name = "${var.project_name}-p2g-docker-build"
  })
}
