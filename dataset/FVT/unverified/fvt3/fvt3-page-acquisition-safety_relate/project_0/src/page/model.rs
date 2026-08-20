use vstd::prelude::*;
use vstd::simple_pptr::{PPtr, PointsTo};

use super::*;
use super::AbstractState;
use super::meta::model::*;
use crate::common::*;

verus! {

pub enum PageState {
    Unused,
    Typed,
    Untyped,
}

pub enum PageOwner {
    Kernel { context_id: int },
    User { thread_id: int },
    Dma,
    Cpu,
    PageTable,
}

pub enum PageUsePermission {
    NoPerm,
    RawPointer,
    PageTableEntry,
    ReadWrite,
}

} // verus!
verus! {

impl PageUsage {
    #[cfg(FALSE)]
    pub fn as_state(&self) -> (res: PageState)
    {
        match &self {
            PageUsage::Unused => PageState::Unused,
            PageUsage::Frame => PageState::Untyped,
            _ => PageState::Typed,
        }
    }

    #[cfg(FALSE)]
    pub fn as_numeric(&self) -> (res: u8)
    {
        match &self {
            PageUsage::Unused => 0,
            PageUsage::Reserved => 1,
            PageUsage::Frame => 32,
            PageUsage::PageTable => 64,
            PageUsage::Meta => 65,
            PageUsage::Kernel => 66,
        }
    }
}

} // verus!
verus! {

/// The tracked struct of the PageModel.
pub tracked struct PageModel {
    pub index: u64,
    pub ghost owners: Set<PageOwner>,
    pub tracked ptr_perm: Tracked<PointsTo<MetaSlot>>,
    // TODO: Add the fields of the model
    pub ghost paddr: int,               // ghost field: physical address of the page
    pub ghost usage: PageUsage,         // ghost field: current usage of the page
    pub ghost ref_count: nat,           // ghost field: reference count of the page
    pub ghost state: PageState,
}

} // verus!
verus! {

impl PageModel {
    pub open spec fn field_invariants(&self) -> bool {
        &&& 0 <= self.index && self.index < MAX_PADDR / PAGE_SIZE
        &&& self.owners.finite()
        &&& FRAME_METADATA_RANGE.start + self.index * META_SLOT_SIZE == self.ptr_perm@.addr()
    }

    pub open spec fn state_invariants(&self) -> bool {
        match self.state {
            PageState::Unused => {
                &&& self.usage == PageUsage::Unused
                &&& self.ref_count == 0
                &&& self.owners.is_empty()
            },
            PageState::Typed => {
                &&& match self.usage {
                    PageUsage::Unused => PageState::Unused,
                    PageUsage::Frame => PageState::Untyped,
                    _ => PageState::Typed,
                } == self.state
                &&& self.ref_count > 0
                &&& !self.owners.is_empty()
                &&& self.ref_count >= self.owners.len() as int
            },
            PageState::Untyped => {
                &&& match self.usage {
                    PageUsage::Unused => PageState::Unused,
                    PageUsage::Frame => PageState::Untyped,
                    _ => PageState::Typed,
                } == self.state
                &&& self.ref_count > 0
                &&& !self.owners.is_empty()
                &&& self.ref_count >= self.owners.len() as int
            },
        }
    }
    // A type invariant is a rule that must always be true for a type’s valid objects.
    pub open spec fn inv(&self) -> bool {
        // TODO: add specification for tracked struct
        &&& self.field_invariants()
        &&& self.state_invariants()
    }

    pub open spec fn step_invariants(&self, next: &Self) -> bool {
        &&& next.index == self.index
    }

    pub open spec fn relate_paddr(&self, paddr: Paddr) -> bool {
        &&& paddr == self.index * PAGE_SIZE
    }

    pub open spec fn is_allocatable(&self) -> bool {
        self.usage == PageUsage::Unused && self.ref_count == 0
    }

    pub open spec fn is_in_use(&self) -> bool {
        self.ref_count > 0 && self.usage != PageUsage::Unused
    }

    pub open spec fn get_state(&self) -> PageState {
        match self.usage {
            PageUsage::Unused => PageState::Unused,
            PageUsage::Frame => PageState::Untyped,
            _ => PageState::Typed,
        }
    }

    pub open spec fn has_usage(&self, u: PageUsage) -> bool {
        self.usage == u
    }

    pub open spec fn relate_page<M: PageMeta>(&self, page: &Page<M>) -> bool {
        &&& FRAME_METADATA_RANGE.start + self.index * META_SLOT_SIZE == page.ptr.addr()
    }

    pub open spec fn relate_meta_slot(&self, slot: &MetaSlot) -> bool {
        &&& FRAME_METADATA_RANGE.start + self.index * META_SLOT_SIZE == slot.id()
    }

    pub open spec fn relate_meta_slot_model(&self, slot: &MetaSlotModel) -> bool {
        &&& self.index * PAGE_SIZE == slot.address
    }

    pub open spec fn relate_meta_slot_model_properties(&self, slot: &MetaSlotModel) -> bool {
        &&& match (self.state, slot.state, slot.usage) {
            (PageState::Unused, MetaSlotState::Unused, PageUsage::Unused) => true,
            (PageState::Untyped, MetaSlotState::Used, PageUsage::Frame) => true,
            (PageState::Typed, MetaSlotState::Used, _) => true,
            _ => false,
        }
        &&& self.usage == slot.usage
        &&& self.ref_count == slot.ref_count
        &&& self.ptr_perm@.addr() == ((slot.address as int - FRAME_METADATA_RANGE.start as int) * 256) as Vaddr
    }

    pub open spec fn relate_meta_slot_full(&self, slot: &MetaSlotModel) -> bool {
        &&& self.relate_meta_slot_model(slot)
        &&& self.relate_meta_slot_model_properties(slot)
    }

}

} // verus!
verus! {

impl<M: PageMeta> Page<M> {
    #[cfg(FALSE)]
    #[verifier::external_body]
    pub fn from_slot(slot: &MetaSlot) -> (res: Page<M>)
    {
        let addr: usize = slot as *const MetaSlot as usize;
        let ptr = PPtr::from_usize(addr);
        Page { ptr, _marker: PhantomData }
    }

    #[cfg(FALSE)]
    #[verifier::external_body]
    pub fn model_from_slot(slot: &MetaSlot) -> (res: Tracked<PageModel>)
    {
        unimplemented!()
    }

    #[cfg(FALSE)]
    pub fn new(slot: &MetaSlot) -> (res: (Page<M>, Tracked<PageModel>))
    {
        let page = Page::from_slot(slot);
        let Tracked(model) = Page::<M>::model_from_slot(slot);
        (page, Tracked(model))
    }
}

// impl<M: PageMeta> Page<M>
} // verus!