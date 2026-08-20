pub mod model;

use aster_common::x86_64::PagingConsts;
use aster_common::prelude::*;
use aster_common::page_table::*;
use aster_common::task::{disable_preempt, DisabledPreemptGuard};

use vstd::prelude::*;
use vstd::arithmetic::power::*;

use vstd_extra::ghost_tree::*;

use model::ConcreteCursor;

use core::ops::Range;
use core::marker::PhantomData;
use core::result::Result;
use core::mem::ManuallyDrop;

verus!{
    pub struct Cursor<'a, M: PageTableMode> {
        /// The lock guards of the cursor. The level 1 page table lock guard is at
        /// index 0, and the level N page table lock guard is at index N - 1.
        ///
        /// When destructing the cursor, the locks will be released in the order
        /// from low to high, exactly the reverse order of the acquisition.
        /// This behavior is ensured by the default drop implementation of Rust:
        /// <https://doc.rust-lang.org/reference/destructors.html>.
        pub guards: [Option<PageTableNode>; 4],
        /// The level of the page table that the cursor points to.
        pub level: PagingLevel,
        /// From `guard_level` to `level`, the locks are held in `guards`.
        pub guard_level: PagingLevel,
        /// The current virtual address that the cursor points to.
        pub va: Vaddr,
        /// The virtual address range that is locked.
        pub barrier_va: Range<Vaddr>,
        pub preempt_guard: DisabledPreemptGuard,
        pub phantom: PhantomData<&'a PageTable<M>>,
    }

}

verus! {

#[cfg(FALSE)]
#[verifier::external_body]
pub fn page_size(level: PagingLevel) -> (res: usize) 
{
    PAGE_SIZE() << (nr_subpage_per_huge::<PagingConsts>().ilog2() as usize * (level as usize - 1))
}

#[cfg(FALSE)]
pub const fn align_down(x: usize, align: usize) -> (res: usize)
{
    let res = x & !(align - 1);
    assert(res <= x) by { admit() };
    assert(res % align == 0) by { admit() };
    res
}

impl<'a, M: PageTableMode> Cursor<'a, M> {
    #[rustc_allow_incoherent_impl]
    pub open spec fn relate_locked_region(self, model: ConcreteCursor) -> bool
    {
        let barrier_lv = NR_LEVELS() - self.guard_level;
        let locked_path = model.tree@.get_path(model.locked_subtree@);
        let barrier_start_path = PageTableTreePathModel::from_va(self.barrier_va.start);
        let barrier_end_path = PageTableTreePathModel::from_va((self.barrier_va.end - 1) as usize);
        barrier_lv == model.locked_subtree@.level && {
            forall|i: int|
                0 <= i < barrier_lv ==> locked_path.index(i) == barrier_start_path@.index(i)
                    && locked_path.index(i) == barrier_end_path@.index(i)
        } && {
            model.locked_subtree@.is_leaf() || barrier_start_path@.index(barrier_lv)
                != barrier_end_path@.index(barrier_lv)
        }
    }

    #[rustc_allow_incoherent_impl]
    pub open spec fn relate(self, model: ConcreteCursor) -> bool
    {
        &&& self.level == NR_LEVELS() - model.path.len()
        &&& self.va == model.path.vaddr()
        &&& self.relate_locked_region(model)
        &&& self.inv()
        &&& model.inv()
        &&& self.barrier_va.start == model.barrier_va_start
        &&& self.barrier_va.end == model.barrier_va_end
        &&& self.level == model.level
        &&& self.guard_level == model.guard_level
        &&& self.va == model.va
    }

    #[rustc_allow_incoherent_impl]
    pub open spec fn inv(self) -> bool {
        &&& 0 < self.level <= self.guard_level
        &&& 0 < self.guard_level <= NR_LEVELS()
        &&& self.barrier_va.start <= self.va < self.barrier_va.end
        &&& self.va % PAGE_SIZE() == 0
        &&& self.va % page_size_at_level::<CONST_NR_LEVELS>(self.level as int) == 0
        &&& self.barrier_va.start < self.barrier_va.end
        &&& self.barrier_va.start % PAGE_SIZE() == 0
        &&& self.barrier_va.end % PAGE_SIZE() == 0
        &&& self.guards.len() == 4
    }

    #[cfg(FALSE)]
    #[rustc_allow_incoherent_impl]
    pub fn virt_addr(&self, Tracked(model): Tracked<ConcreteCursor>) -> (res: Vaddr)
    {
        self.va
    }

    #[cfg(FALSE)]
    #[rustc_allow_incoherent_impl]
    pub fn preempt_guard(&self) -> (res: &DisabledPreemptGuard) {
        &self.preempt_guard
    }

    /// Goes down a level to a child page table.
    #[cfg(FALSE)]
    #[rustc_allow_incoherent_impl]
    fn push_level(&mut self, node: PageTableNode, Tracked(model): Tracked<&ConcreteCursor>)
    {
        self.level = self.level - 1;

        self.guards.set((self.level - 1) as usize, Some(node));
    }

    /// Goes up a level.
    ///
    /// We release the current page if it has no mappings since the cursor
    /// only moves forward. And if needed we will do the final cleanup using
    /// this method after re-walk when the cursor is dropped.
    ///
    /// This method requires locks acquired before calling it. The discarded
    /// level will be unlocked.
    #[cfg(FALSE)]
    #[rustc_allow_incoherent_impl]
    fn pop_level(&mut self, Tracked(model): Tracked<&ConcreteCursor>)
    {

        self.guards.set((self.level - 1) as usize, None);
        self.level = self.level + 1;
    }

    /// Traverses forward in the current level to the next PTE.
    ///
    /// If reached the end of a page table node, it leads itself up to the next page of the parent
    /// page if possible.
    #[cfg(FALSE)]
    #[rustc_allow_incoherent_impl]
    #[verifier::external_body]
    pub fn move_forward(&mut self, mut model: Tracked<&ConcreteCursor>)
    {

        let size = page_size(self.level);
        let aligned = align_down(self.va, size);
        let next_va = aligned + size;

        while self.level < self.guard_level && pte_index(next_va, self.level) == 0
        {

            self.pop_level(model);

        }

        self.va = next_va;
    }
}

} // verus!