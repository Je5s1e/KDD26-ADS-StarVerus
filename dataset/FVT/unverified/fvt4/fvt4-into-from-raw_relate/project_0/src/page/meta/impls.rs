use std::fs::read;

use vstd::prelude::*;
use crate::rust_core_mem::*;
use crate::common::*;

use super::*;
use super::model::*;

verus! {

/// # Write of the `MetaSlotInner` to the `MetaSlot`.
///
/// Verus (and also safe Rust) does not support writing value to
/// the union type. So we use a more verbose way to define the
/// new object of the `MetaSlotInner`.
impl MetaSlotInner {
    #[cfg(FALSE)]
    pub fn new<M: PageMeta>() -> (res: Self) {
        match M::get_usage() {
            PageUsage::Frame => Self { _frame: manually_drop(super::FrameMeta::default()) },
            PageUsage::PageTable => Self {
                _pt: manually_drop(super::PageTablePageMeta::default()),
            },
            _ => Self { _others: [0u8;0] },
        }
    }
}

} // verus!
verus! {

impl MetaSlot {
    /// Simulate the initial state of the `MetaSlot`.
    ///
    /// This function is purely logical and not used for the implementation.
    /// It is defined for verify the invariants of the `MetaSlot`.
    #[cfg(FALSE)]
    pub fn init() -> (res: (Self, Tracked<MetaSlotModel>))
    {
        let (cell, Tracked(cell_perm)) = PCell::empty();
        let usage = AtomicU8::new(Ghost(cell), 0, Tracked(ActualUsage::Unused(cell_perm)));
        let (ref_count, Tracked(ref_count_perm)) = PAtomicU32::new(0);
        let slot = MetaSlot { _inner: cell, usage, ref_count };
        assume(slot.inv());
        (slot, Tracked(model))
    }

    /// implements `self.usage.compare_exchange(0, u)`
    #[cfg(FALSE)]
    pub fn claim(&self, usage: PageUsage, Tracked(model): Tracked<MetaSlotModel>) -> (res: (
        bool,
        Tracked<MetaSlotModel>,
    ))
    {
        let u = usage.as_u8();
        let tracked mut inner_perm = None;
        let cas =
            atomic_with_ghost!(
        &self.usage =>
        compare_exchange(0, u);
        update prev -> next;
        ghost g => {
            match g {
                ActualUsage::Unused(perm) => {
                    g = ActualUsage::Used(usage);
                    inner_perm = Some(perm);
                },
                _ => {
                    g = g;
                },
            }
        }
    );
        if cas.is_ok() {
            return (true, Tracked(model));
        }
        (false, Tracked(model))
    }

    /// implements `self.ref_count.fetch_add(1)` during `from_unused()`
    #[cfg(FALSE)]
    pub fn inc0(&self, mut model: Tracked<MetaSlotModel>) -> (res: (u32, Tracked<MetaSlotModel>))
    {
        let tracked mut unwrap_model: MetaSlotModel = model.get();
        let n = self.ref_count.fetch_add(Tracked(unwrap_model.ref_count_perm.borrow_mut()), 1);
        let tracked model = MetaSlotModel { ref_count: 1u32, ..unwrap_model };
        (n, Tracked(model))
    }

    /// implements `self.ref_count.fetch_add(1)` for `inc_ref_count()`
    #[cfg(FALSE)]
    pub fn inc(&self, mut model: Tracked<MetaSlotModel>) -> (res: (u32, Tracked<MetaSlotModel>))
    {
        let tracked mut unwrap_model: MetaSlotModel = model.get();
        let n = self.ref_count.fetch_add(Tracked(unwrap_model.ref_count_perm.borrow_mut()), 1);
        let tracked model = MetaSlotModel {
            ref_count: (unwrap_model.ref_count + 1) as u32,
            ..unwrap_model
        };
        (n, Tracked(model))
    }

    /// implements `self.ref_count.fetch_add(1)` for `drop()`
    #[cfg(FALSE)]
    pub fn dec(&self, mut model: Tracked<MetaSlotModel>) -> (res: (u32, Tracked<MetaSlotModel>))
    {
        let tracked mut unwrap_model: MetaSlotModel = model.get();
        let n = self.ref_count.fetch_sub(Tracked(unwrap_model.ref_count_perm.borrow_mut()), 1);
        let tracked model = MetaSlotModel {
            ref_count: (unwrap_model.ref_count@ - 1) as u32,
            ..unwrap_model
        };
        (n, Tracked(model))
    }

    /// implements `(ptr as *mut M).write(M::default())` for `from_unused()`
    #[cfg(FALSE)]
    pub fn put_inner(&self, inner: MetaSlotInner, mut model: Tracked<MetaSlotModel>) -> (res:
        Tracked<MetaSlotModel>)
    {
        let tracked mut unwrap_model: MetaSlotModel = model.get();
        let tracked mut perm: PointsTo<MetaSlotInner> =
            unwrap_model.inner_perm.tracked_unwrap().get();
        self._inner.put(Tracked(&mut perm), inner);
        let tracked model = MetaSlotModel { inner_perm: Some(Tracked(perm)), ..unwrap_model };
        Tracked(model)
    }

    /// seal the `inner` for `from_unused()`
    ///
    /// This function is purely logical and not used for the implementation.
    #[cfg(FALSE)]
    pub fn seal(&self, mut model: Tracked<MetaSlotModel>) -> (res: Tracked<MetaSlotModel>)
    {
        let tracked mut unwrap_model: MetaSlotModel = model.get();
        let tracked model = MetaSlotModel { state: MetaSlotState::Used, ..unwrap_model };
        Tracked(model)
    }

    /// complete M::on_drop() for `drop_as_last()`
    ///
    /// This function is purely logical and not used for the implementation.
    #[cfg(FALSE)]
    pub fn clear_inner(&self, mut model: Tracked<MetaSlotModel>) -> (res: Tracked<MetaSlotModel>)
    {
        let tracked mut unwrap_model: MetaSlotModel = model.get();
        let tracked mut perm: PointsTo<MetaSlotInner> =
            unwrap_model.inner_perm.tracked_unwrap().get();
        self._inner.take(Tracked(&mut perm));
        let tracked model = MetaSlotModel {
            state: MetaSlotState::Finalizing,
            inner_perm: Some(Tracked(perm)),
            ..unwrap_model
        };
        Tracked(model)
    }

    /// implements `self.usage.store(0)` for `drop_as_last()`
    #[cfg(FALSE)]
    pub fn clear(&self, mut model: Tracked<MetaSlotModel>) -> (res: Tracked<MetaSlotModel>)
    {
        let tracked mut unwrap_model: MetaSlotModel = model.get();
        let tracked mut perm: PointsTo<MetaSlotInner> =
            unwrap_model.inner_perm.tracked_unwrap().get();
        atomic_with_ghost!(
        &self.usage =>
        store(0);
        update prev -> next;
        ghost g => {
            g = ActualUsage::Unused(perm)
        }
    );
        let tracked model = MetaSlotModel {
            state: MetaSlotState::Unused,
            inner_perm: None,
            usage: PageUsage::Unused,
            ..unwrap_model
        };

        Tracked(model)
    }
}

} // verus!
