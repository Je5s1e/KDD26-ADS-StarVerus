pub mod meta;
pub mod model;
pub mod proofs;
pub mod specs;

use vstd::prelude::*;
use vstd::simple_pptr::{PPtr, PointsTo};

use std::marker::PhantomData;
use std::{ops::Range, sync::atomic::*, mem::size_of};
use crate::common::*;
use crate::abstract_state::*;

use meta::*;
use meta::model::{MetaSlotState, MetaSlotModel};
use specs::*;
use model::*;

verus! {

/// A page with a statically-known usage, whose metadata is represented by `M`.
pub struct Page<M: PageMeta> {
    pub ptr: PPtr<MetaSlot>,
    pub _marker: PhantomData<M>,
}

} // verus!

verus! {
impl<M: PageMeta> Page<M> {
    // A type invariant is a rule that must always be true for a type’s valid objects.
    pub open spec fn inv(&self) -> bool {
        // Address must be aligned to META_SLOT_SIZE
        &&& self.ptr.addr() % (META_SLOT_SIZE as usize) == 0
        // Address must fall within the metadata range
        &&& self.ptr.addr() >= FRAME_METADATA_RANGE.start as int
        &&& self.ptr.addr() < FRAME_METADATA_RANGE.start as int + (MAX_NR_PAGES * META_SLOT_SIZE) as int
    }

    // The real struct and the tracked struct are interrelated
    pub open spec fn relate(&self, state: &PageModel) -> bool {
        &&& self.inv()
        &&& state.inv()
        &&& self.ptr.addr() == FRAME_METADATA_RANGE.start + state.index * META_SLOT_SIZE
    }

    pub open spec fn relate_meta_slot(&self, slot: &MetaSlot) -> bool {
        self.ptr.addr() == slot.id()
    }

    // TODO: add specification
}
    
} // verus!
verus! {

impl<M: PageMeta> Page<M> {
    #[cfg(FALSE)]
    pub fn from_unused(paddr: Paddr) -> (res: (
        Option<Self>,
    ))
    {
        let (slot,) = MetaSlot::from_paddr(paddr);

        let (page,) = Page::<M>::new(slot);

        let usage = M::get_usage();

        let (rv,) = slot.claim(usage);
        if !rv {
            let r = (None,);
            return r;
        }

        let (_) = slot.inc0();

        let inner = MetaSlotInner::new::<M>();

        let r = (Some(page),);
        r
    }
}

} // verus!