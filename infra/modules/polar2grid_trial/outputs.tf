output "ecr_repository_url" {
  description = "URL of the private Polar2Grid ECR repository"
  value       = aws_ecr_repository.polar2grid.repository_url
}

output "docker_build_project_name" {
  description = "Name of the CodeBuild project that builds the Polar2Grid image"
  value       = aws_codebuild_project.p2g_docker_build.name
}

output "job_definition_name" {
  description = "Name of the Batch job definition (submit it to the existing agg-queue)"
  value       = aws_batch_job_definition.p2g.name
}
