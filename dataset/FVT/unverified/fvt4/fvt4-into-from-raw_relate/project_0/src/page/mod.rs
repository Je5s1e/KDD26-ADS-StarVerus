pub mod meta;
pub mod model;
pub mod proofs;
pub mod specs;

use vstd::prelude::*;
use vstd::simple_pptr::*;

use std::marker::PhantomData;
use std::{ops::Range, sync::atomic::*};
use crate::common::*;
use crate::abstract_state::*;
use crate::rust_core_mem::*;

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

    // Get the metadata slot associated with this page
    pub open spec fn meta_slot(&self) -> Vaddr {
        self.ptr.addr() as Vaddr
    }
}
    
} // verus!
verus! {

global layout usize is size == 8;

use core::mem::size_of;

impl<M: PageMeta> Page<M> {
    #[cfg(FALSE)]
    pub fn from_unused(paddr: Paddr) -> (res: (Option<Self>,))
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

    #[cfg(FALSE)]
    pub fn paddr(&self) -> (res: Paddr)
    {
        meta_to_page(self.ptr.addr() as Vaddr)
    }

    /// Forget the handle to the page.
    ///
    /// This will result in the page being leaked without calling the custom dropper.
    ///
    /// A physical address to the page is returned in case the page needs to be
    /// restored using [`Page::from_raw`] later. This is useful when some architectural
    /// data structures need to hold the page handle such as the page table.
    #[cfg(FALSE)]
    #[allow(unused)]
    pub fn into_raw(self) -> (res: (
        Paddr,
    ))
    {
        let paddr = self.paddr();
        //        let slot = MetaSlot::concrete_from_paddr(paddr);
        //        let Tracked(model) = Page::<M>::model_from_slot(slot);
        //        assert (model == s.get_page(paddr)) by {
        //            Page::<M>::model_from_slot_relate_abstract_data(paddr, &slot, &model, &s);
        //        };
        //        assert(s.get_page(paddr).invariants()) by {
        //            self.lemma_has_valid_paddr_implies_get_page_satisfies_invariants(s);
        //        };

        //core::mem::forget(self);
        forget_wrapper(self);
        (paddr,)
    }

    /// Restore a forgotten `Page` from a physical address.
    ///
    /// # Safety
    ///
    /// The caller should only restore a `Page` that was previously forgotten using
    /// [`Page::into_raw`].
    ///
    /// And the restoring operation should only be done once for a forgotten
    /// `Page`. Otherwise double-free will happen.
    ///
    /// Also, the caller ensures that the usage of the page is correct. There's
    /// no checking of the usage in this function.
    #[cfg(FALSE)]
    pub unsafe fn from_raw(paddr: Paddr) -> (res: (
        Self,
    ))
    {
        let vaddr = page_to_meta(paddr);
        let ptr = PPtr::from_usize(vaddr as usize);

        let p = Self { ptr, _marker: PhantomData };

        (Self { ptr, _marker: PhantomData },)
    }
}

} // verus!