variable "vpc_id" {
  type = string
}

variable "reporting_password" {
  type      = string
  sensitive = true
}

variable "api_token" {
  type    = string
  default = "tok-8f3a91c2d7e64b0f"
}

variable "token_ttl_seconds" {
  type    = number
  default = 3600
}

variable "secret_name" {
  type    = string
  default = "prod/app/database"
}

variable "password_min_length" {
  default = 16
}
