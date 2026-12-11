# api.tf
# Job of this file: the front door. Amazon API Gateway receives web requests and
# hands each one to the Lambda function.
#
# This is an "HTTP API", the leaner and cheaper of API Gateway's two kinds.
# It bills per request. With no requests it costs nothing.

# The API itself: a name and a web address.
resource "aws_apigatewayv2_api" "main" {
  name          = local.api_name
  protocol_type = "HTTP"
  description   = "Who-to-target API for the Ad Incrementality Engine."
}

# INTEGRATION = what a route is wired to. Here: the Lambda function.
# AWS_PROXY means the whole request is passed to the function as-is.
resource "aws_apigatewayv2_integration" "api" {
  api_id                 = aws_apigatewayv2_api.main.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.api.invoke_arn
  payload_format_version = "2.0"
}

# ROUTES = method plus path. Only these two exist. Anything else gets a 404 from API Gateway.
resource "aws_apigatewayv2_route" "health" {
  api_id    = aws_apigatewayv2_api.main.id
  route_key = "GET /health"
  target    = "integrations/${aws_apigatewayv2_integration.api.id}"
}

resource "aws_apigatewayv2_route" "plan" {
  api_id    = aws_apigatewayv2_api.main.id
  route_key = "POST /plan"
  target    = "integrations/${aws_apigatewayv2_integration.api.id}"
}

# STAGE = a deployed copy of the API. "$default" means the address has no extra path piece.
# THE COST CAP lives here: requests above the rate limit are refused with a 429
# before they ever reach the function, so they cost nothing to run.
resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.main.id
  name        = "$default"
  auto_deploy = true

  default_route_settings {
    throttling_rate_limit  = var.api_rate_limit
    throttling_burst_limit = var.api_burst_limit
  }
}

# Permission for API Gateway to call the function. Without this the front door
# reaches the function and is turned away. Limited to THIS API.
resource "aws_lambda_permission" "api" {
  statement_id  = "AllowThisApiToCallTheFunction"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.main.execution_arn}/*/*"
}
