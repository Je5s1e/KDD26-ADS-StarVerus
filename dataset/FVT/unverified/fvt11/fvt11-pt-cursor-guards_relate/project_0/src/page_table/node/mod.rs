pub mod model;

use aster_common::x86_64::PagingConsts;
use model::*;
use vstd::prelude::*;
use vstd_extra::array_ptr::*;
use vstd::raw_ptr;
use vstd::simple_pptr::*;

use aster_common::prelude::*;
use aster_common::page_table::node::*;
use aster_common::x86_64::page_table_entry::*;
use aster_common::x86_64::kspace::*;
use aster_common::x86_64::mm::*;
use aster_common::page::meta::*;
use aster_common::page::Page;

use crate::page_table::node::model::{NR_ENTRIES, NR_LEVELS};
use core::marker::PhantomData;
use std::borrow::BorrowMut;

verus! {

impl RawPageTableNode {
    // The real struct and the tracked struct are interrelated
    #[rustc_allow_incoherent_impl]
    pub open spec fn relate(self, model: PageTableNodeValue) -> bool {
        self.paddr() == model.paddr
        // TODO: add specification for relate
    }

    #[cfg(FALSE)]
    #[rustc_allow_incoherent_impl]
    #[verifier::external_body]
    pub fn clone_shallow(&self, Tracked(model): Tracked<&mut PageTableNodeModel>) -> (res:
        RawPageTableNode)
    {
        unimplemented!()/*        model.borrow_mut().value.nr_raws = model.borrow().value.nr_raws + 1;
        Self {
            raw: self.raw,
            level: self.level,
            _phantom: PhantomData,
        } */

    }

    /// Converts a raw handle to an accessible handle by pertaining the lock.
    #[cfg(FALSE)]
    #[rustc_allow_incoherent_impl]
    pub(super) fn lock(self) -> PageTableNode {
        PageTableNode { page: Page { ptr: PPtr::from_addr(self.paddr()), _marker: PhantomData } }
    }
}

impl PageTableNode {

    // The real struct and the tracked struct are interrelated
    #[rustc_allow_incoherent_impl]
    pub open spec fn relate(self, model: PageTableNodeValue) -> bool {
        &&& self.paddr() == model.paddr
        &&& model.is_locked == true
    }

    #[cfg(FALSE)]
    #[rustc_allow_incoherent_impl]
    #[verifier::external_body]
    pub fn read_pte(&self, idx: usize, model: Tracked<&PageTableNodeModel>) -> (res: PageTableEntry)
    {
        let ptr = ArrayPtr::<PageTableEntry, NR_ENTRIES>::from_addr(paddr_to_vaddr(self.paddr()));
        let tracked perms = model.borrow()@.borrow_value().borrow_perms().tracked_borrow();
        ptr.get(Tracked(&perms), idx)
    }

    #[cfg(FALSE)]
    #[rustc_allow_incoherent_impl]
    pub fn write_pte(
        &self,
        idx: usize,
        entry: PageTableEntry,
        Tracked(model): Tracked<&mut PageTableNodeModel>,
    )
    {
        let ptr = ArrayPtr::<PageTableEntry, NR_ENTRIES>::from_addr(paddr_to_vaddr(self.paddr()));
        pt_node_write_pte(Tracked(model), ptr, idx, entry);
    }

    #[cfg(FALSE)]
    #[rustc_allow_incoherent_impl]
    pub fn drop(&self, Tracked(model): Tracked<PageTableNodeModel>)
    {
        let ptr = ArrayPtr::<PageTableEntry, NR_ENTRIES>::from_addr(paddr_to_vaddr(self.paddr()));
        pt_node_free(Tracked(model), ptr);
    }
}

} // verus!
