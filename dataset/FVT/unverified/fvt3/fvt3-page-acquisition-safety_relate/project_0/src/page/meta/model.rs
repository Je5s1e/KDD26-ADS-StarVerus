//! The model of a metadata slot. It includes:
//! - The model of the metadata slot: `MetaSlotModel`.
//! - The invariants for both MetaSlot and MetaSlotModel.
//! - The primitives for MetaSlot.
use vstd::prelude::*;
use vstd::cell::*;
use vstd::atomic::*;
use vstd::atomic_ghost::*;

use super::PageMeta;
use super::{PageUsage, MetaSlot, MetaSlotInner};
use crate::common::*;

verus! {

/// The actual usage of the MetaSlot.
///
/// It could be `Unused`, and at then contains Permission to write
/// to the `_inner` field.
///
/// When it turns into `Used`, it contains the actual usage of the page
/// and the Permission is transferred to the owner of the MetaSlot.
/// This realize the intention that we only allow the MetaSlot to be
/// typed once.
pub tracked enum ActualUsage {
    Unused(PointsTo<MetaSlotInner>),
    Used(PageUsage),
}

} // verus!
verus! {

/// Internal state of the MetaSlot.
#[derive(PartialEq)]
pub ghost enum MetaSlotState {
    Unused,
    Claimed,
    Used,
    Finalizing,
}

} // verus!
verus! {

/// The logical model of a metadata slot.The tracked struct of the real struct.
pub tracked struct MetaSlotModel {
    pub tracked ref_count_perm: Tracked<PermissionU32>,
    pub tracked inner_perm: Option<Tracked<PointsTo<MetaSlotInner>>>,
    // TODO: Add the fields of the model
    pub ghost state: MetaSlotState,           // ghost field: tracks the current state of the metadata slot
    pub ghost usage: PageUsage,               // ghost field: abstracts the usage type of the page
    pub ghost address: int,                   // ghost field: abstracts the physical address associated with this slot
    pub ghost ref_count: nat,                 // ghost field: abstracts the reference count of the slot
}

impl MetaSlotModel {
    // A type invariant is a rule that must always be true for a type’s valid objects.
    pub open spec fn inv(&self) -> bool {
        // TODO: add specification for tracked struct
        &&& self.ref_count <= 0xffffffffusize as nat  // From MetaSlotModel inv: ref_count bound
        &&& self.address >= 0                         // From MetaSlotModel inv: address lower bound
        &&& self.address < MAX_PADDR as int           // From MetaSlotModel inv: address upper bound
        &&& self.ref_count_perm@.value() == self.ref_count  // From MetaSlotModel inv: ref_count permission ID consistency
        &&& self.address % META_SLOT_SIZE as int == 0            // From MetaSlotModel inv: address alignment
        &&& match self.state {
            MetaSlotState::Unused => {
                &&& self.usage == PageUsage::Unused
                &&& self.ref_count == 0
                &&& self.inner_perm.is_none()
            },
            MetaSlotState::Claimed => {
                &&& self.inner_perm.is_some()
                &&& self.usage != PageUsage::Unused
            },
            MetaSlotState::Used => {
                &&& self.inner_perm.is_some()
                &&& self.inner_perm.unwrap()@.is_init()
                &&& self.usage != PageUsage::Unused
            },
            MetaSlotState::Finalizing => {
                &&& self.usage != PageUsage::Unused
                &&& self.inner_perm.unwrap()@.is_uninit()
                &&& self.inner_perm.is_some()
            }
        }
    }

    // TODO: add specification
    pub open spec fn is_usable(&self) -> bool {
        self.state == MetaSlotState::Claimed || self.state == MetaSlotState::Used
    }

    pub open spec fn can_be_claimed(&self) -> bool {
        self.state == MetaSlotState::Unused
    }

    pub open spec fn is_finalizing(&self) -> bool {
        self.state == MetaSlotState::Finalizing
    }

    pub open spec fn usage_as_numeric(&self) -> int {
        match self.usage {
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

//
// # Primitives for MetaSlot
//
impl MetaSlot {
    #[cfg(FALSE)]
    #[verifier::external_body]
    pub fn concrete_from_paddr(paddr: Paddr) -> (res: &'static Self)
    {
        let vaddr = page_to_meta(paddr);
        let ptr = vaddr as *const MetaSlot;
        unsafe { &*ptr }
    }

    ///
    /// MetaSlot is statically bind to a physical address. In this case, we need to
    /// provide the hypothesis that a concrete MetaSlot derived from `paddr` is
    /// indeed attached to that physical address.
    ///
    #[cfg(FALSE)]
    #[verifier::external_body]
    pub fn model_from_paddr(paddr: Paddr) -> (res: Tracked<MetaSlotModel>)
    {
        unimplemented!()
    }

    #[cfg(FALSE)]
    pub fn from_paddr(paddr: Paddr) -> (res: (&'static Self,))
    {
        let slot: &'static MetaSlot = MetaSlot::concrete_from_paddr(paddr);
        (slot,)
    }

    #[cfg(FALSE)]
    #[verifier::external_body]
    pub fn as_meta_slot_ptr(&self) -> (res: Vaddr)
    {
        self as *const MetaSlot as Vaddr
    }
}

} // verus!