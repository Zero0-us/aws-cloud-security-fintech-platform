resource "aws_vpc_peering_connection" "soc" {
  for_each = var.enable_soc_vpc_peering ? toset(var.vpc_ids) : []

  vpc_id        = each.value
  peer_owner_id = var.soc_account_id
  peer_vpc_id   = var.soc_vpc_id
  peer_region   = var.soc_vpc_region
  auto_accept   = false

  tags = {
    Name        = "fin-${var.environment}-${each.value}-to-soc"
    Environment = var.environment
    Peer        = "soc"
    Side        = "requester"
  }
}

resource "aws_route" "workload_to_soc" {
  for_each = var.enable_soc_vpc_peering ? var.soc_vpc_peering_route_table_map : {}

  route_table_id            = each.key
  destination_cidr_block    = var.soc_vpc_cidr
  vpc_peering_connection_id = aws_vpc_peering_connection.soc[each.value].id
}
