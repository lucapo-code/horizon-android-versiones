fn kin_submit(
    game: &crate::game::Game<'_>,
    block: &str,
    state: horizon_client::mod_api::BlockStateId,
    entity: &horizon_client::mod_api::ModBlockEntity,
    draw: &mut crate::game::native_block_entity_draw::BlockEntityDraw,
) {
    crate::game::create_kin::submit(game, block, state, entity, draw);
}
